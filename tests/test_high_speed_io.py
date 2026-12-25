"""Unit & integration tests for the 200-300+ MB/s I/O engine and modular feature packages."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src import __version__
from src.config.models import ActionType
from src.features.carpetas import CreateFolderService, create_directory, validate_folder_name
from src.features.copiar import (
    ConflictAction,
    ConflictDecision,
    ConflictInfo,
    CopyService,
    build_conflict_info,
    execute_copy,
)
from src.features.mover import MoveService, execute_move, undo_move_batch
from src.features.programas import ProgramLauncherService
from src.features.sistema import SystemActionResult, execute_system_shortcut
from src.features.syncer import (
    DeletionMode,
    FolderPair,
    SyncAction,
    SyncMode,
    SyncOptions,
    compare_folder_pairs,
    execute_sync,
)
from src.shared.io_engine import (
    FastIOConfig,
    IOTransferCancelledError,
    copy_file_unbuffered_pipelined,
    fast_copy_file,
    fast_move_file,
    run_tiered_batch,
)


class TestHighSpeedIOEngine(unittest.TestCase):
    """Validates double-buffered unbuffered I/O, exact EOF truncation, mtime, cancel, and tiering."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_version_is_1_2_0(self) -> None:
        from src.core.legal_texts import TERMS_AND_CONDITIONS_TEXT

        self.assertEqual(__version__, "1.2.0")
        self.assertIn("QuickShortcut v1.2.0", TERMS_AND_CONDITIONS_TEXT)

    def test_unbuffered_double_buffered_copy_preserves_unaligned_size_hash_and_mtime(self) -> None:
        src = self.root / "large_unaligned.bin"
        dst = self.root / "large_unaligned_copy.bin"
        # 10 MB + 137 bytes (non-multiple of 4096 sector size!)
        block = bytes(range(256)) * 4096  # 1 MB deterministic pattern
        payload = block * 10 + b"UNALIGNED_TAIL_137" + (b"X" * 119)
        src.write_bytes(payload)
        past = time.time() - 3600.0
        os.utime(src, (past, past))

        reported_chunks: list[int] = []
        ok = copy_file_unbuffered_pipelined(
            str(src),
            str(dst),
            on_bytes=reported_chunks.append,
            config=FastIOConfig(unbuffered_chunk_size=4 * 1024 * 1024),
        )
        self.assertTrue(ok)
        self.assertEqual(dst.stat().st_size, len(payload))
        self.assertAlmostEqual(dst.stat().st_mtime, src.stat().st_mtime, delta=0.05)
        self.assertEqual(sum(reported_chunks), len(payload))
        self.assertEqual(
            hashlib.sha256(dst.read_bytes()).hexdigest(),
            hashlib.sha256(payload).hexdigest(),
        )

    def test_unbuffered_copy_cleans_partial_file_on_cancel(self) -> None:
        src = self.root / "cancel_large.bin"
        dst = self.root / "cancel_large_out.bin"
        src.write_bytes(b"A" * (12 * 1024 * 1024))
        cancel = threading.Event()

        def _cancel_after_first_chunk(_n: int) -> None:
            cancel.set()

        with self.assertRaises(IOTransferCancelledError):
            copy_file_unbuffered_pipelined(
                str(src),
                str(dst),
                cancel_event=cancel,
                on_bytes=_cancel_after_first_chunk,
                config=FastIOConfig(unbuffered_chunk_size=4 * 1024 * 1024),
            )
        self.assertFalse(dst.exists())

    def test_fast_copy_and_move_handle_small_and_large_files_with_readonly_overwrite(self) -> None:
        small_src = self.root / "small.txt"
        small_dst = self.root / "small_dst.txt"
        small_src.write_text("hola mundo", encoding="utf-8")
        small_dst.write_text("viejo", encoding="utf-8")
        os.chmod(small_dst, 0o444)

        fast_copy_file(str(small_src), str(small_dst), size_hint=10, fail_if_exists=False)
        self.assertEqual(small_dst.read_text(encoding="utf-8"), "hola mundo")

        move_src = self.root / "to_move.bin"
        move_dst = self.root / "moved.bin"
        move_src.write_bytes(b"M" * (5 * 1024 * 1024 + 33))
        fast_move_file(
            str(move_src),
            str(move_dst),
            same_drive=False,  # Force cross-drive unbuffered copy + native delete path
            replace_existing=True,
            size_hint=move_src.stat().st_size,
        )
        self.assertFalse(move_src.exists())
        self.assertEqual(move_dst.stat().st_size, 5 * 1024 * 1024 + 33)

    def test_tiered_batch_scheduler_processes_mixed_small_and_large_items(self) -> None:
        items = [(f"small_{i}", 1024) for i in range(40)] + [
            (f"large_{i}", 8 * 1024 * 1024) for i in range(3)
        ]
        seen: list[str] = []
        lock = threading.Lock()

        def _work(item: tuple[str, int]) -> None:
            with lock:
                seen.append(item[0])

        res = run_tiered_batch(
            items,
            size_getter=lambda x: x[1],
            worker_fn=_work,
            on_error=lambda _i, exc: self.fail(f"Unexpected error: {exc}"),
            max_workers=4,
            large_workers=2,
        )
        self.assertFalse(res.cancelled)
        self.assertEqual(res.processed_count, 43)
        self.assertEqual(len(seen), 43)


class TestModularFeatureServices(unittest.TestCase):
    """Validates direct usage of each vertical-slice feature folder package."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.src_dir = self.root / "origen"
        self.dst_dir = self.root / "destino"
        self.src_dir.mkdir()
        self.dst_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_copiar_and_mover_services_roundtrip_and_undo(self) -> None:
        big_file = self.src_dir / "video_demo.bin"
        big_file.write_bytes(b"V" * (5 * 1024 * 1024 + 17))

        copy_service = CopyService()
        copy_report = copy_service.copy([big_file], self.dst_dir)
        self.assertEqual(copy_report.success_count, 1)
        self.assertFalse(copy_report.has_errors)
        self.assertTrue((self.dst_dir / "video_demo.bin").exists())
        self.assertEqual((self.dst_dir / "video_demo.bin").stat().st_size, 5 * 1024 * 1024 + 17)

        move_service = MoveService()
        move_report = move_service.move([big_file], self.dst_dir)
        self.assertEqual(move_report.success_count, 1)
        self.assertEqual(move_report.renamed_count, 1)
        self.assertFalse(big_file.exists())

        undo_report = move_service.undo(move_report.succeeded)
        self.assertEqual(undo_report.success_count, 1)
        self.assertTrue(big_file.exists())

    def test_carpetas_and_programas_and_syncer_feature_packages(self) -> None:
        folder_svc = CreateFolderService()
        created = folder_svc.create(self.dst_dir, "2026/Modular")
        self.assertTrue(created.is_dir())
        self.assertEqual(validate_folder_name("A/B"), ["A", "B"])

        prog_svc = ProgramLauncherService()
        missing = prog_svc.launch(r"C:\NoExiste\fake_binary_123.exe")
        self.assertIsInstance(missing, SystemActionResult)
        self.assertFalse(missing.success)

        # Direct Syncer feature test with a 5 MB file through unbuffered pipeline
        (self.src_dir / "sync_big.bin").write_bytes(b"S" * (5 * 1024 * 1024 + 99))
        cmp_res = compare_folder_pairs(
            [FolderPair(str(self.src_dir), str(self.dst_dir))],
            options=SyncOptions(sync_mode=SyncMode.UPDATE),
            default_included=True,
        )
        rep = execute_sync(
            cmp_res.items,
            options=SyncOptions(
                sync_mode=SyncMode.UPDATE,
                deletion_mode=DeletionMode.PERMANENT,
            ),
        )
        self.assertEqual(rep.errors, [])
        self.assertEqual((self.dst_dir / "sync_big.bin").stat().st_size, 5 * 1024 * 1024 + 99)


class TestCopyConflictResolution(unittest.TestCase):
    """Validates interactive file-system-style conflict prompts for Copiar."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.src_dir = self.root / "src"
        self.dst_dir = self.root / "dst"
        self.src_dir.mkdir()
        self.dst_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_copy_conflict_overwrite_replaces_existing_readonly_file(self) -> None:
        src_file = self.src_dir / "doc.txt"
        dst_file = self.dst_dir / "doc.txt"
        src_file.write_text("version nueva", encoding="utf-8")
        dst_file.write_text("version vieja", encoding="utf-8")
        os.chmod(dst_file, 0o444)

        seen: list[ConflictInfo] = []

        def _resolver(info: ConflictInfo) -> ConflictDecision:
            seen.append(info)
            return ConflictDecision(action=ConflictAction.OVERWRITE)

        report = execute_copy([src_file], self.dst_dir, conflict_resolver=_resolver)
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0].is_dir)
        self.assertEqual(report.success_count, 1)
        self.assertEqual(report.overwritten_count, 1)
        self.assertEqual(report.renamed_count, 0)
        self.assertEqual(dst_file.read_text(encoding="utf-8"), "version nueva")
        self.assertFalse((self.dst_dir / "doc (1).txt").exists())

    def test_copy_conflict_rename_keeps_both_files(self) -> None:
        src_file = self.src_dir / "foto.png"
        dst_file = self.dst_dir / "foto.png"
        src_file.write_bytes(b"NEW_PNG")
        dst_file.write_bytes(b"OLD_PNG")

        report = execute_copy(
            [src_file],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.RENAME),
        )
        self.assertEqual(report.success_count, 1)
        self.assertEqual(report.renamed_count, 1)
        self.assertEqual(dst_file.read_bytes(), b"OLD_PNG")
        self.assertEqual((self.dst_dir / "foto (1).png").read_bytes(), b"NEW_PNG")

    def test_copy_conflict_skip_and_cancel(self) -> None:
        src_a = self.src_dir / "a.txt"
        src_b = self.src_dir / "b.txt"
        src_a.write_text("new_a", encoding="utf-8")
        src_b.write_text("new_b", encoding="utf-8")
        (self.dst_dir / "a.txt").write_text("old_a", encoding="utf-8")

        skip_report = execute_copy(
            [src_a, src_b],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.SKIP),
        )
        self.assertEqual(skip_report.success_count, 1)
        self.assertEqual(len(skip_report.skipped), 1)
        self.assertEqual((self.dst_dir / "a.txt").read_text(encoding="utf-8"), "old_a")
        self.assertEqual((self.dst_dir / "b.txt").read_text(encoding="utf-8"), "new_b")

        # Cancel on conflict must stop before copying anything
        src_c = self.src_dir / "c.txt"
        src_c.write_text("new_c", encoding="utf-8")
        cancel_report = execute_copy(
            [src_a, src_c],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.CANCEL),
        )
        self.assertTrue(cancel_report.cancelled)
        self.assertEqual(cancel_report.success_count, 0)
        self.assertFalse((self.dst_dir / "c.txt").exists())

    def test_copy_conflict_apply_to_all_prompts_only_once(self) -> None:
        sources: list[Path] = []
        for idx in range(3):
            s = self.src_dir / f"item_{idx}.txt"
            d = self.dst_dir / f"item_{idx}.txt"
            s.write_text(f"new_{idx}", encoding="utf-8")
            d.write_text(f"old_{idx}", encoding="utf-8")
            sources.append(s)

        calls: list[ConflictInfo] = []

        def _resolver(info: ConflictInfo) -> ConflictDecision:
            calls.append(info)
            return ConflictDecision(action=ConflictAction.OVERWRITE, apply_to_all=True)

        report = execute_copy(sources, self.dst_dir, conflict_resolver=_resolver)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].remaining_conflicts, 2)
        self.assertEqual(report.success_count, 3)
        self.assertEqual(report.overwritten_count, 3)
        for idx in range(3):
            self.assertEqual((self.dst_dir / f"item_{idx}.txt").read_text(encoding="utf-8"), f"new_{idx}")

    def test_copy_conflict_folder_replace_removes_stale_content_and_same_file_guard(self) -> None:
        src_folder = self.src_dir / "Proyecto"
        dst_folder = self.dst_dir / "Proyecto"
        src_folder.mkdir()
        (dst_folder / "sub_antigua").mkdir(parents=True)
        (src_folder / "shared.txt").write_text("nuevo", encoding="utf-8")
        (src_folder / "only_src.txt").write_text("extra", encoding="utf-8")
        (dst_folder / "shared.txt").write_text("viejo", encoding="utf-8")
        stale_file = dst_folder / "only_dst.txt"
        stale_file.write_text("viejo_sobrante", encoding="utf-8")
        os.chmod(stale_file, 0o444)
        (dst_folder / "sub_antigua" / "antiguo.txt").write_text("antiguo", encoding="utf-8")

        prompts: list[ConflictInfo] = []

        def _resolver(info: ConflictInfo) -> ConflictDecision:
            prompts.append(info)
            return ConflictDecision(action=ConflictAction.OVERWRITE, apply_to_all=False)

        report = execute_copy(
            [src_folder],
            self.dst_dir,
            conflict_resolver=_resolver,
        )
        self.assertFalse(report.has_errors)
        self.assertEqual(len(prompts), 1)
        self.assertTrue(prompts[0].is_dir)
        self.assertEqual(report.success_count, 1)
        self.assertEqual(report.overwritten_count, 1)
        self.assertEqual((dst_folder / "shared.txt").read_text(encoding="utf-8"), "nuevo")
        self.assertEqual((dst_folder / "only_src.txt").read_text(encoding="utf-8"), "extra")
        self.assertFalse(stale_file.exists())
        self.assertFalse((dst_folder / "sub_antigua").exists())
        self.assertEqual(list(self.dst_dir.glob(".__qs_replace_*")), [])

        # Copying a file onto itself with OVERWRITE must skip safely without truncating it
        same = self.dst_dir / "solo.txt"
        same.write_text("intacto", encoding="utf-8")
        same_rep = execute_copy(
            [same],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertEqual(same_rep.success_count, 0)
        self.assertEqual(len(same_rep.skipped), 1)
        self.assertEqual(same.read_text(encoding="utf-8"), "intacto")

        # Copying a folder onto itself with OVERWRITE must skip safely without deleting it
        same_dir_rep = execute_copy(
            [dst_folder],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertEqual(same_dir_rep.success_count, 0)
        self.assertEqual(len(same_dir_rep.skipped), 1)
        self.assertTrue((dst_folder / "shared.txt").exists())

        # Copying a nested subfolder over its own ancestor with OVERWRITE must be rejected safely
        nested_same_name = dst_folder / "sub" / "Proyecto"
        nested_same_name.mkdir(parents=True)
        (nested_same_name / "keep.txt").write_text("seguro", encoding="utf-8")
        anc_rep = execute_copy(
            [nested_same_name],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertTrue(anc_rep.has_errors)
        self.assertEqual(anc_rep.success_count, 0)
        self.assertTrue((nested_same_name / "keep.txt").exists())

    def test_copy_empty_folder_and_replace_nonempty_destination_with_empty(self) -> None:
        empty_src = self.src_dir / "Vacia"
        empty_src.mkdir()

        first_rep = execute_copy([empty_src], self.dst_dir)
        self.assertFalse(first_rep.has_errors)
        self.assertEqual(first_rep.success_count, 1)
        self.assertTrue((self.dst_dir / "Vacia").is_dir())

        # Populate destination folder with old content, then overwrite with empty source folder
        (self.dst_dir / "Vacia" / "viejo.txt").write_text("obsoleto", encoding="utf-8")
        rep = execute_copy(
            [empty_src],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertFalse(rep.has_errors)
        self.assertEqual(rep.success_count, 1)
        self.assertEqual(rep.overwritten_count, 1)
        self.assertTrue((self.dst_dir / "Vacia").is_dir())
        self.assertEqual(list((self.dst_dir / "Vacia").iterdir()), [])

    def test_copy_folder_replace_rolls_back_on_cancel(self) -> None:
        src_folder = self.src_dir / "RollbackDir"
        dst_folder = self.dst_dir / "RollbackDir"
        src_folder.mkdir()
        dst_folder.mkdir()
        (src_folder / "big.bin").write_bytes(b"N" * (5 * 1024 * 1024))
        (dst_folder / "original.txt").write_text("preservar", encoding="utf-8")

        cancel = threading.Event()

        def _on_progress(prog: object) -> None:
            phase = getattr(prog, "phase", "")
            if phase == "transferring":
                cancel.set()

        rep = execute_copy(
            [src_folder],
            self.dst_dir,
            progress_callback=_on_progress,
            cancel_event=cancel,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertTrue(rep.cancelled)
        self.assertTrue((dst_folder / "original.txt").exists())
        self.assertEqual((dst_folder / "original.txt").read_text(encoding="utf-8"), "preservar")
        self.assertEqual(list(self.dst_dir.glob(".__qs_replace_*")), [])

    def test_copy_overwrite_hidden_destination_file(self) -> None:
        import ctypes

        src_f = self.src_dir / "oculto.txt"
        dst_f = self.dst_dir / "oculto.txt"
        src_f.write_text("contenido nuevo", encoding="utf-8")
        dst_f.write_text("contenido oculto viejo", encoding="utf-8")
        if os.name == "nt":
            ctypes.windll.kernel32.SetFileAttributesW(str(dst_f), 0x02)  # FILE_ATTRIBUTE_HIDDEN

        rep = execute_copy(
            [src_f],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertFalse(rep.has_errors)
        self.assertEqual(rep.success_count, 1)
        self.assertEqual(dst_f.read_text(encoding="utf-8"), "contenido nuevo")

    def test_move_conflicts_same_and_cross_volume_preserve_skipped_and_replace_dirs(self) -> None:
        from unittest.mock import patch

        now = time.time()

        # 1) Same-volume MOVE OVERWRITE on a read-only file
        s_file = self.src_dir / "reporte.txt"
        d_file = self.dst_dir / "reporte.txt"
        s_file.write_text("v2", encoding="utf-8")
        d_file.write_text("v1", encoding="utf-8")
        os.chmod(d_file, 0o444)

        rep_file = execute_move(
            [s_file],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertFalse(rep_file.has_errors)
        self.assertEqual(rep_file.success_count, 1)
        self.assertEqual(rep_file.overwritten_count, 1)
        self.assertFalse(s_file.exists())
        self.assertEqual(d_file.read_text(encoding="utf-8"), "v2")

        # 2) Same-volume MOVE OVERWRITE on a directory replaces destination completely
        s_dir = self.src_dir / "CarpetaMove"
        d_dir = self.dst_dir / "CarpetaMove"
        s_dir.mkdir()
        d_dir.mkdir()
        (s_dir / "nuevo.txt").write_text("nuevo", encoding="utf-8")
        (d_dir / "viejo.txt").write_text("viejo", encoding="utf-8")

        rep_dir = execute_move(
            [s_dir],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.OVERWRITE),
        )
        self.assertFalse(rep_dir.has_errors)
        self.assertEqual(rep_dir.success_count, 1)
        self.assertEqual(rep_dir.overwritten_count, 1)
        self.assertFalse(s_dir.exists())
        self.assertEqual((d_dir / "nuevo.txt").read_text(encoding="utf-8"), "nuevo")
        self.assertFalse((d_dir / "viejo.txt").exists())

        # 3) Same-volume MOVE RENAME_TARGET keeps existing as (1) and moves source to original name
        s_rt = self.src_dir / "nota.txt"
        d_rt = self.dst_dir / "nota.txt"
        s_rt.write_text("entrante", encoding="utf-8")
        d_rt.write_text("previo", encoding="utf-8")

        rep_rt = execute_move(
            [s_rt],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(action=ConflictAction.RENAME_TARGET),
        )
        self.assertFalse(rep_rt.has_errors)
        self.assertEqual(rep_rt.target_renamed_count, 1)
        self.assertFalse(s_rt.exists())
        self.assertEqual((self.dst_dir / "nota.txt").read_text(encoding="utf-8"), "entrante")
        self.assertEqual((self.dst_dir / "nota (1).txt").read_text(encoding="utf-8"), "previo")

        # 4) Conditional MOVE (OVERWRITE_OLDER) on a directory must NOT delete skipped source files
        for label, force_cross in (("same_vol", False), ("cross_vol", True)):
            with self.subTest(mode=label):
                src_m = self.src_dir / f"Mix_{label}"
                dst_m = self.dst_dir / f"Mix_{label}"
                src_m.mkdir()
                dst_m.mkdir()

                s_new = src_m / "actualizado.txt"
                d_old = dst_m / "actualizado.txt"
                s_new.write_text("src_newer", encoding="utf-8")
                d_old.write_text("dst_older", encoding="utf-8")
                os.utime(s_new, (now, now))
                os.utime(d_old, (now - 300, now - 300))

                s_old = src_m / "conservar_en_origen.txt"
                d_new = dst_m / "conservar_en_origen.txt"
                s_old.write_text("src_older_must_survive", encoding="utf-8")
                d_new.write_text("dst_newer", encoding="utf-8")
                os.utime(s_old, (now - 300, now - 300))
                os.utime(d_new, (now, now))

                if force_cross:
                    with (
                        patch("src.features.copiar.planner.is_same_device", return_value=False),
                        patch("src.features.mover.worker.is_same_device", return_value=False),
                    ):
                        rep_m = execute_move(
                            [src_m],
                            self.dst_dir,
                            conflict_resolver=lambda _info: ConflictDecision(
                                action=ConflictAction.OVERWRITE_OLDER, apply_to_all=True
                            ),
                        )
                else:
                    rep_m = execute_move(
                        [src_m],
                        self.dst_dir,
                        conflict_resolver=lambda _info: ConflictDecision(
                            action=ConflictAction.OVERWRITE_OLDER, apply_to_all=True
                        ),
                    )
                self.assertFalse(rep_m.has_errors)
                self.assertEqual(d_old.read_text(encoding="utf-8"), "src_newer")
                self.assertFalse(s_new.exists())
                # Skipped file MUST stay untouched in destination AND survive intact in source
                self.assertEqual(d_new.read_text(encoding="utf-8"), "dst_newer")
                self.assertTrue(s_old.exists())
                self.assertEqual(s_old.read_text(encoding="utf-8"), "src_older_must_survive")

    def test_copy_conflict_overwrite_all_older_files(self) -> None:
        now = time.time()
        # a.txt: source newer -> MUST overwrite
        s_a = self.src_dir / "a.txt"
        d_a = self.dst_dir / "a.txt"
        s_a.write_text("nuevo_a", encoding="utf-8")
        d_a.write_text("viejo_a", encoding="utf-8")
        os.utime(s_a, (now, now))
        os.utime(d_a, (now - 120, now - 120))

        # b.txt: destination newer -> MUST skip
        s_b = self.src_dir / "b.txt"
        d_b = self.dst_dir / "b.txt"
        s_b.write_text("viejo_b", encoding="utf-8")
        d_b.write_text("reciente_b", encoding="utf-8")
        os.utime(s_b, (now - 300, now - 300))
        os.utime(d_b, (now, now))

        calls = 0

        def _resolver(_info: ConflictInfo) -> ConflictDecision:
            nonlocal calls
            calls += 1
            return ConflictDecision(action=ConflictAction.OVERWRITE_OLDER, apply_to_all=True)

        rep = execute_copy([s_a, s_b], self.dst_dir, conflict_resolver=_resolver)
        self.assertEqual(calls, 1)
        self.assertEqual(rep.success_count, 1)
        self.assertEqual(rep.overwritten_count, 1)
        self.assertEqual(len(rep.skipped), 1)
        self.assertEqual(d_a.read_text(encoding="utf-8"), "nuevo_a")
        self.assertEqual(d_b.read_text(encoding="utf-8"), "reciente_b")

    def test_copy_conflict_replace_smaller_and_replace_size_different(self) -> None:
        # smaller.bin: dst smaller (4B) than src (20B) -> replaced by REPLACE_SMALLER
        # larger.bin: dst larger (30B) than src (10B) -> skipped by REPLACE_SMALLER, replaced by REPLACE_SIZE_DIFF
        # same.bin: identical size (10B vs 10B) -> skipped by both
        s_small = self.src_dir / "smaller.bin"
        d_small = self.dst_dir / "smaller.bin"
        s_small.write_bytes(b"S" * 20)
        d_small.write_bytes(b"D" * 4)

        s_large = self.src_dir / "larger.bin"
        d_large = self.dst_dir / "larger.bin"
        s_large.write_bytes(b"L" * 10)
        d_large.write_bytes(b"X" * 30)

        s_same = self.src_dir / "same.bin"
        d_same = self.dst_dir / "same.bin"
        s_same.write_bytes(b"A" * 10)
        d_same.write_bytes(b"B" * 10)

        rep_smaller = execute_copy(
            [s_small, s_large, s_same],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(
                action=ConflictAction.REPLACE_SMALLER, apply_to_all=True
            ),
        )
        self.assertEqual(rep_smaller.success_count, 1)
        self.assertEqual(d_small.read_bytes(), b"S" * 20)
        self.assertEqual(d_large.read_bytes(), b"X" * 30)
        self.assertEqual(d_same.read_bytes(), b"B" * 10)

        # Now REPLACE_SIZE_DIFF replaces larger.bin (10 != 30) and skips smaller.bin (20 == 20) & same.bin (10 == 10)
        rep_diff = execute_copy(
            [s_small, s_large, s_same],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(
                action=ConflictAction.REPLACE_SIZE_DIFF, apply_to_all=True
            ),
        )
        self.assertEqual(rep_diff.success_count, 1)
        self.assertEqual(d_large.read_bytes(), b"L" * 10)
        self.assertEqual(d_same.read_bytes(), b"B" * 10)

    def test_copy_conflict_rename_target_and_rename_older_target(self) -> None:
        now = time.time()
        # RENAME_TARGET: existing dst moves to doc (1).txt, incoming src takes doc.txt
        s1 = self.src_dir / "doc.txt"
        d1 = self.dst_dir / "doc.txt"
        s1.write_text("entrante", encoding="utf-8")
        d1.write_text("existente", encoding="utf-8")

        rep_rt = execute_copy(
            [s1],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(
                action=ConflictAction.RENAME_TARGET, apply_to_all=True
            ),
        )
        self.assertFalse(rep_rt.has_errors)
        self.assertEqual(rep_rt.success_count, 1)
        self.assertEqual(rep_rt.target_renamed_count, 1)
        self.assertEqual((self.dst_dir / "doc.txt").read_text(encoding="utf-8"), "entrante")
        self.assertEqual((self.dst_dir / "doc (1).txt").read_text(encoding="utf-8"), "existente")

        # RENAME_OLDER_TARGET on two files: old_dst is older -> renamed & replaced; fresh_dst is newer -> skipped
        s_old = self.src_dir / "video.mp4"
        d_old = self.dst_dir / "video.mp4"
        s_old.write_bytes(b"NEW_VIDEO")
        d_old.write_bytes(b"OLD_VIDEO")
        os.utime(s_old, (now, now))
        os.utime(d_old, (now - 3600, now - 3600))

        s_fresh = self.src_dir / "keep.mp4"
        d_fresh = self.dst_dir / "keep.mp4"
        s_fresh.write_bytes(b"STALE_SRC")
        d_fresh.write_bytes(b"FRESH_DST")
        os.utime(s_fresh, (now - 3600, now - 3600))
        os.utime(d_fresh, (now, now))

        rep_rot = execute_copy(
            [s_old, s_fresh],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(
                action=ConflictAction.RENAME_OLDER_TARGET, apply_to_all=True
            ),
        )
        self.assertFalse(rep_rot.has_errors)
        self.assertEqual(rep_rot.success_count, 1)
        self.assertEqual(rep_rot.target_renamed_count, 1)
        self.assertEqual(len(rep_rot.skipped), 1)
        self.assertEqual((self.dst_dir / "video.mp4").read_bytes(), b"NEW_VIDEO")
        self.assertEqual((self.dst_dir / "video (1).mp4").read_bytes(), b"OLD_VIDEO")
        self.assertEqual((self.dst_dir / "keep.mp4").read_bytes(), b"FRESH_DST")
        self.assertFalse((self.dst_dir / "keep (1).mp4").exists())

    def test_copy_conflict_folder_merge_with_rename_older_target(self) -> None:
        now = time.time()
        src_folder = self.src_dir / "Media"
        dst_folder = self.dst_dir / "Media"
        src_folder.mkdir()
        dst_folder.mkdir()

        s_clip = src_folder / "clip.mp4"
        d_clip = dst_folder / "clip.mp4"
        s_clip.write_bytes(b"CLIP_V2")
        d_clip.write_bytes(b"CLIP_V1")
        os.utime(s_clip, (now, now))
        os.utime(d_clip, (now - 600, now - 600))

        rep = execute_copy(
            [src_folder],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(
                action=ConflictAction.RENAME_OLDER_TARGET, apply_to_all=True
            ),
        )
        self.assertFalse(rep.has_errors)
        self.assertEqual((dst_folder / "clip.mp4").read_bytes(), b"CLIP_V2")
        self.assertEqual((dst_folder / "clip (1).mp4").read_bytes(), b"CLIP_V1")


class TestStaticAndGuiStartupIntegrity(unittest.TestCase):
    """Guards against missing imports in method bodies and broken PySide6 startup."""

    def test_zero_undefined_names_across_src(self) -> None:
        import ast
        import builtins

        builtin_names = set(dir(builtins)) | {
            "__file__",
            "__name__",
            "__doc__",
            "__package__",
            "__spec__",
            "__annotations__",
        }
        issues: list[tuple[str, int, str]] = []
        src_root = PROJECT_ROOT / "src"

        for path in sorted(src_root.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            mod_defs = set(builtin_names)
            for node in tree.body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    for alias in node.names:
                        mod_defs.add(alias.asname or alias.name.split(".")[0])
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    mod_defs.add(node.name)
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        for n in ast.walk(target):
                            if isinstance(n, ast.Name):
                                mod_defs.add(n.id)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    mod_defs.add(node.target.id)
                elif isinstance(node, (ast.Try, ast.If)):
                    for sub in ast.walk(node):
                        if isinstance(sub, (ast.Import, ast.ImportFrom)):
                            for alias in sub.names:
                                mod_defs.add(alias.asname or alias.name.split(".")[0])
                        elif isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Store):
                            mod_defs.add(sub.id)
                        elif isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                            mod_defs.add(sub.name)

            for node in tree.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                local_defs = set(mod_defs)
                for child in ast.walk(node):
                    if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
                        local_defs.add(child.id)
                    elif (
                        isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        and child is not node
                    ):
                        local_defs.add(child.name)
                    elif isinstance(child, (ast.Import, ast.ImportFrom)):
                        for alias in child.names:
                            local_defs.add(alias.asname or alias.name.split(".")[0])
                    elif isinstance(child, ast.ExceptHandler) and child.name:
                        local_defs.add(child.name)
                    elif isinstance(child, ast.arg):
                        local_defs.add(child.arg)

                def _check_expr(n: ast.AST) -> None:
                    if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                        if n.id not in local_defs:
                            issues.append((path.as_posix(), n.lineno, n.id))
                    elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        for d in (
                            *n.args.defaults,
                            *(x for x in n.args.kw_defaults if x is not None),
                        ):
                            _check_expr(d)
                        for dec in n.decorator_list:
                            _check_expr(dec)
                        for stmt in n.body:
                            _check_expr(stmt)
                    elif isinstance(n, ast.AnnAssign):
                        if n.value is not None:
                            _check_expr(n.value)
                    elif isinstance(n, ast.ClassDef):
                        for b in n.bases:
                            _check_expr(b)
                        for dec in n.decorator_list:
                            _check_expr(dec)
                        for stmt in n.body:
                            _check_expr(stmt)
                    else:
                        for ch in ast.iter_child_nodes(n):
                            _check_expr(ch)

                for stmt in node.body:
                    _check_expr(stmt)

        self.assertEqual(issues, [], f"Undefined names found in src/: {issues}")

    def test_all_qt_windows_and_dialogs_instantiate_cleanly(self) -> None:
        from PySide6.QtWidgets import QApplication

        from src import main as app_main
        from src.config.models import AppSettings, Shortcut
        from src.features.copiar.ui import FileConflictDialog, FileInUseDialog
        from src.features.syncer.ui import SyncerWindow, _SyncOptionsDialog
        from src.shared.io_engine import FileLockInfo
        from src.ui.components import (
            ActionConfirmationDialog,
            CreateFolderDialog,
        )
        from src.ui.theme import DARK_PALETTE
        from src.ui.views import ShortcutDialog, TransferProgressDialog

        with tempfile.TemporaryDirectory() as td:
            old_appdata = os.environ.get("APPDATA")
            os.environ["APPDATA"] = td
            try:
                qt_app = QApplication.instance() or QApplication([])
                qm = app_main.QuickMoveApplication(qt_app)  # type: ignore[arg-type]
                qm._window.set_state(
                    shortcuts=[Shortcut(hotkey="Ctrl+Alt+1", action=ActionType.COPY, destination=td)],
                    settings=AppSettings(),
                    conflicts={},
                    paused=False,
                    history=[],
                    can_undo_move=False,
                )
                sample_p = Path(td) / "demo.txt"
                sample_p.write_text("demo", encoding="utf-8")
                conflict_info = build_conflict_info(sample_p, sample_p, remaining_conflicts=2)
                sd = ShortcutDialog(existing_shortcuts=[], palette=DARK_PALETTE, is_dark=True)
                cd = ActionConfirmationDialog("Test", "Mover", "Detalle", DARK_PALETTE, True)
                fc = FileConflictDialog(conflict_info, DARK_PALETTE, True)
                self.assertIn("El archivo de destino ya existe", fc.windowTitle())
                self.assertIn(f"v{__version__}", fc.windowTitle())

                # Verify folder conflict dialog shows "Sobrescribir" / "Sobrescribir todos" (never "Fusionar")
                from PySide6.QtWidgets import QPushButton, QToolButton

                dir_src = Path(td) / "dir_a"
                dir_dst = Path(td) / "dir_b"
                dir_src.mkdir()
                dir_dst.mkdir()
                dir_conflict = build_conflict_info(
                    dir_src, dir_dst, is_dir=True, action=ActionType.MOVE
                )
                fc_dir = FileConflictDialog(dir_conflict, DARK_PALETTE, True)
                tile_texts = [btn.text() for btn in fc_dir.findChildren(QToolButton)]
                push_texts = [btn.text() for btn in fc_dir.findChildren(QPushButton)]
                self.assertIn("Sobrescribir", tile_texts)
                self.assertIn("Sobrescribir todos", tile_texts)
                self.assertFalse(any("Fusionar" in t for t in tile_texts + push_texts))
                self.assertIn("Cancelar movimiento", push_texts)

                cf = CreateFolderDialog(td, DARK_PALETTE, True)
                pd = TransferProgressDialog(
                    ActionType.COPY, td, td, 2, threading.Event(), DARK_PALETTE, True
                )
                fl = FileInUseDialog(
                    FileLockInfo(
                        path=sample_p,
                        operation="Mover",
                        detail="Archivo en uso (Win32 32)",
                        locking_processes=("Microsoft Word",),
                        attempt=1,
                    ),
                    DARK_PALETTE,
                    True,
                )
                sw = SyncerWindow(DARK_PALETTE, True, AppSettings())
                od = _SyncOptionsDialog(SyncOptions(), DARK_PALETTE, True)
                self.assertEqual(qm._window._brand_sub.text(), f"QuickShortcut v{__version__}")
                self.assertIn(f"v{__version__}", qm._window.windowTitle())
                self.assertIn(f"v{__version__}", sw.windowTitle())
                self.assertIn(f"v{__version__}", fl.windowTitle())
                for centered_dlg in (sd, cd, fc, fc_dir, cf, pd, fl, od):
                    self.assertTrue(bool(centered_dlg.property("_qs_center_installed")))
                qt_app.processEvents()
                for dlg in (sd, cd, fc, fc_dir, cf, pd, fl, od, sw):
                    dlg.close()
                qm._window.allow_close()
                qm._window.close()
            finally:
                if old_appdata is None:
                    os.environ.pop("APPDATA", None)
                else:
                    os.environ["APPDATA"] = old_appdata


class TestV120FeaturesAndFileLockControl(unittest.TestCase):
    """Validates v1.2.0 start-in-tray, centered full-file pickers, and file-in-use retry/cancel."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.src_dir = self.root / "src"
        self.dst_dir = self.root / "dst"
        self.src_dir.mkdir()
        self.dst_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    @staticmethod
    def _open_exclusive_win32_handle(path: Path) -> int:
        """Acquire a Win32 handle with share_mode=0 so other I/O hits ERROR_SHARING_VIOLATION."""
        from src.shared.io_engine.win32_api import (
            FILE_ATTRIBUTE_NORMAL,
            GENERIC_READ,
            GENERIC_WRITE,
            INVALID_HANDLE_VALUE,
            KERNEL32,
            OPEN_EXISTING,
        )

        assert KERNEL32 is not None
        handle = KERNEL32.CreateFileW(
            str(path),
            GENERIC_READ | GENERIC_WRITE,
            0,  # No sharing -> triggers ERROR_SHARING_VIOLATION (32)
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )
        assert handle and handle != INVALID_HANDLE_VALUE
        return int(handle)

    @staticmethod
    def _close_win32_handle(handle: int | None) -> None:
        from src.shared.io_engine.win32_api import KERNEL32

        if handle is not None and KERNEL32 is not None:
            KERNEL32.CloseHandle(handle)

    def test_start_in_tray_setting_roundtrip_and_startup_behavior(self) -> None:
        from unittest.mock import patch

        from PySide6.QtWidgets import QApplication

        from src import main as app_main
        from src.config.models import AppSettings
        from src.config.storage import ShortcutStorage

        cfg_path = self.root / "shortcuts_config.json"
        storage = ShortcutStorage(config_path=cfg_path)
        self.assertFalse(AppSettings().start_in_tray)

        storage.save([], AppSettings(start_in_tray=True))
        loaded = storage.load_with_status()
        self.assertTrue(loaded.settings.start_in_tray)

        # Verify QuickMoveApplication.run() keeps MainWindow hidden when start_in_tray=True
        old_appdata = os.environ.get("APPDATA")
        os.environ["APPDATA"] = str(self.root)
        try:
            qt_app = QApplication.instance() or QApplication([])
            qm = app_main.QuickMoveApplication(qt_app)  # type: ignore[arg-type]
            qm._storage = storage
            with (
                patch.object(qm._tray, "start"),
                patch.object(qm._tray, "stop"),
                patch.object(qm._hotkey_manager, "start"),
                patch.object(qm._hotkey_manager, "stop"),
                patch.object(qm._hotkey_manager, "sync_shortcuts", return_value={}),
                patch.object(qm._window, "show_window") as mock_show,
                patch.object(qt_app, "exec", return_value=0),
                patch("src.app.application.QSystemTrayIcon.isSystemTrayAvailable", return_value=True),
            ):
                rc = qm.run()
            self.assertEqual(rc, 0)
            mock_show.assert_not_called()
        finally:
            if old_appdata is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old_appdata

    def test_directory_picker_uses_native_win11_dialog_showing_all_files_and_centering(self) -> None:
        from src.ui.components.native_file_dialog import (
            CLSID_FILE_OPEN_DIALOG,
            FOLDER_DIALOG_CLIENT_GUID,
            FOLDER_SENTINEL_NAME,
            FOS_DONTADDTORECENT,
            FOS_FILEMUSTEXIST,
            FOS_FORCEFILESYSTEM,
            FOS_NOVALIDATE,
            FOS_OVERWRITEPROMPT,
            FOS_PATHMUSTEXIST,
            FOS_PICKFOLDERS,
            IID_IFILE_OPEN_DIALOG,
            center_native_win32_dialog,
            compute_native_folder_dialog_options,
            resolve_ok_button_directory,
            resolve_picked_directory,
        )

        # Verify native Windows 11 IFileOpenDialog (no Save dialog Hide Folders / Save as type pane)
        from src.ui.components.native_file_dialog import WM_CLOSE

        self.assertEqual(WM_CLOSE, 0x0010)
        self.assertEqual(CLSID_FILE_OPEN_DIALOG.upper(), "{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}")
        self.assertEqual(IID_IFILE_OPEN_DIALOG.upper(), "{D57C7288-D4AD-4768-BE02-9D969532D960}")
        self.assertTrue(FOLDER_DIALOG_CLIENT_GUID.startswith("{"))

        flags = compute_native_folder_dialog_options(
            FOS_OVERWRITEPROMPT | FOS_PICKFOLDERS | FOS_FILEMUSTEXIST
        )
        self.assertEqual(flags & FOS_PICKFOLDERS, 0)
        self.assertEqual(flags & FOS_OVERWRITEPROMPT, 0)
        self.assertEqual(flags & FOS_FILEMUSTEXIST, 0)
        self.assertTrue(bool(flags & FOS_NOVALIDATE))
        self.assertTrue(bool(flags & FOS_PATHMUSTEXIST))
        self.assertTrue(bool(flags & FOS_DONTADDTORECENT))
        self.assertTrue(bool(flags & FOS_FORCEFILESYSTEM))

        # Sentinel filename inside a directory resolves cleanly to that directory
        sentinel_result = str(self.dst_dir / FOLDER_SENTINEL_NAME)
        self.assertEqual(resolve_picked_directory(sentinel_result), str(self.dst_dir))

        # Clicking an existing file inside a directory resolves cleanly to its parent folder
        sample_file = self.dst_dir / "documento.pdf"
        sample_file.write_bytes(b"PDF")
        self.assertEqual(resolve_picked_directory(str(sample_file)), str(self.dst_dir))

        # Selecting an existing directory directly resolves to that directory
        self.assertEqual(resolve_picked_directory(str(self.dst_dir)), str(self.dst_dir))

        # Single-clicking a subfolder (GetSelectedItems) + clicking "Seleccionar carpeta" selects it
        sub = self.dst_dir / "ProyectoAlpha"
        sub.mkdir()
        self.assertEqual(
            resolve_ok_button_directory(
                selected_item_path=None,
                typed_name=None,
                current_folder_path=str(self.dst_dir),
                selected_items=[str(sub)],
            ),
            str(sub),
        )
        self.assertEqual(
            resolve_ok_button_directory(
                selected_item_path=str(sub),
                typed_name=FOLDER_SENTINEL_NAME,
                current_folder_path=str(self.dst_dir),
            ),
            str(sub),
        )
        # Clicking a file in the list + clicking "Seleccionar carpeta" selects the current folder
        self.assertEqual(
            resolve_ok_button_directory(
                selected_item_path=str(sample_file),
                typed_name=sample_file.name,
                current_folder_path=str(self.dst_dir),
                selected_items=[str(sample_file)],
            ),
            str(self.dst_dir),
        )
        # Typing a relative existing folder name resolves to that subfolder
        self.assertEqual(
            resolve_ok_button_directory(
                selected_item_path=None,
                typed_name="ProyectoAlpha",
                current_folder_path=str(self.dst_dir),
            ),
            str(sub),
        )

        # WH_CBT deferred centering context manager installs and unhooks cleanly
        with center_native_win32_dialog(topmost=False):
            pass

    def test_siempre_admin_toggle_64bit_hinstance_and_switch_animation_revert(self) -> None:
        from unittest.mock import MagicMock, patch

        from PySide6.QtWidgets import QApplication

        from src import main as app_main
        from src.features.sistema.elevation import relaunch_as_administrator
        from src.ui.components import AnimatedToggleSwitch

        # 1) 64-bit HINSTANCE with high bit set (> 32) must count as UAC success
        fake_shell32 = MagicMock()
        fake_shell32.ShellExecuteW.return_value = 0x00007FF880001234
        with patch("ctypes.windll.shell32", fake_shell32):
            res = relaunch_as_administrator(is_admin_fn=lambda: False)
        self.assertTrue(res.success)

        # 2) AnimatedToggleSwitch.set_checked_silent(False) stops in-flight animation cleanly
        qt_app = QApplication.instance() or QApplication([])
        sw = AnimatedToggleSwitch(checked=False)
        sw.click()  # Starts animation toward 1.0
        sw.set_checked_silent(False, animate=False)
        qt_app.processEvents()
        self.assertFalse(sw.isChecked())
        self.assertEqual(sw._offset, 0.0)
        sw.close()

        # 3) _restart_as_admin stops hotkeys before UAC and restores them if UAC is cancelled
        fake_app = app_main.QuickMoveApplication.__new__(app_main.QuickMoveApplication)
        fake_app._hotkey_manager = MagicMock()
        fake_app._on_release_mutex = MagicMock()
        fake_app._on_reacquire_mutex = MagicMock()
        fake_app._sync_hotkeys = MagicMock()
        fake_app._window = MagicMock()
        fake_app.shutdown = MagicMock()
        fail_res = SystemActionResult(success=False, title="Cancelado", message="UAC cancelado")
        with (
            patch.object(app_main, "is_running_as_admin", return_value=False),
            patch("src.app.application.relaunch_as_administrator", return_value=fail_res),
        ):
            ok = fake_app._restart_as_admin()
        self.assertFalse(ok)
        fake_app._hotkey_manager.stop.assert_called_once()
        fake_app._on_release_mutex.assert_called_once()
        fake_app._on_reacquire_mutex.assert_called_once()
        fake_app._hotkey_manager.start.assert_called_once()
        fake_app._sync_hotkeys.assert_called_once_with(notify_conflicts=False)

    def test_shortcut_worker_pool_and_io_buffer_pool_reuse(self) -> None:
        from src.app.worker_pool import ShortcutWorkerPool
        from src.shared.io_engine.unbuffered_copy import _BUFFER_POOL, _copy_file2_win32

        # 1) Pre-warmed ShortcutWorkerPool executes tasks with low latency and stops cleanly
        pool = ShortcutWorkerPool(size=2)
        pool.start()
        done = threading.Event()
        received: list[int] = []
        pool.submit(lambda v: (received.append(v), done.set()), 42)
        self.assertTrue(done.wait(timeout=3.0))
        self.assertEqual(received, [42])
        pool.stop()

        # 2) Reusable VirtualAlloc buffer pool returns the exact same aligned pointer on reuse
        if os.name == "nt":
            size = 4096 * 4
            ptr1 = _BUFFER_POOL.acquire(size)
            self.assertNotEqual(ptr1, 0)
            _BUFFER_POOL.release(size, ptr1)
            ptr2 = _BUFFER_POOL.acquire(size)
            self.assertEqual(ptr1, ptr2)
            _BUFFER_POOL.release(size, ptr2)

            # 3) Win11 CopyFile2 path copies cleanly
            src_f = self.src_dir / "copy2_test.bin"
            dst_f = self.dst_dir / "copy2_test.bin"
            src_f.write_bytes(b"WIN11_COPYFILE2" * 1024)
            ok = _copy_file2_win32(
                str(src_f),
                str(dst_f),
                fail_if_exists=False,
                no_buffering=False,
                cancel_event=None,
                size_hint=src_f.stat().st_size,
                on_bytes=None,
            )
            self.assertTrue(ok)
            self.assertEqual(dst_f.read_bytes(), src_f.read_bytes())

    def test_file_in_use_retry_and_cancel_for_move_copy_and_syncer(self) -> None:
        if os.name != "nt":
            self.skipTest("Win32 file lock test requires Windows.")

        from src.shared.io_engine import FileLockAction, FileLockInfo

        # 1) MOVE a locked file -> user closes app & clicks RETRY -> succeeds on attempt 2
        locked_src = self.src_dir / "documento_abierto.docx"
        locked_src.write_bytes(b"CONTENIDO_IMPORTANTE")
        handle_box: list[int | None] = [self._open_exclusive_win32_handle(locked_src)]
        prompts: list[FileLockInfo] = []

        def _release_and_retry(info: FileLockInfo) -> FileLockAction:
            prompts.append(info)
            self._close_win32_handle(handle_box[0])
            handle_box[0] = None
            return FileLockAction.RETRY

        try:
            rep = execute_move([locked_src], self.dst_dir, lock_resolver=_release_and_retry)
        finally:
            self._close_win32_handle(handle_box[0])

        self.assertFalse(rep.has_errors)
        self.assertFalse(rep.cancelled)
        self.assertEqual(len(prompts), 1)
        self.assertEqual(prompts[0].path.name, "documento_abierto.docx")
        self.assertEqual(rep.success_count, 1)
        self.assertFalse(locked_src.exists())
        self.assertEqual((self.dst_dir / "documento_abierto.docx").read_bytes(), b"CONTENIDO_IMPORTANTE")

        # 2) MOVE a locked file -> user clicks CANCEL -> cancelled cleanly, file untouched
        cancel_src = self.src_dir / "bloqueado_cancelar.xlsx"
        cancel_src.write_bytes(b"EXCEL_DATA")
        h_cancel = self._open_exclusive_win32_handle(cancel_src)
        cancel_prompts: list[FileLockInfo] = []
        try:
            rep_cancel = execute_move(
                [cancel_src],
                self.dst_dir,
                lock_resolver=lambda info: (cancel_prompts.append(info) or FileLockAction.CANCEL),
            )
        finally:
            self._close_win32_handle(h_cancel)

        self.assertTrue(rep_cancel.cancelled)
        self.assertEqual(len(cancel_prompts), 1)
        self.assertTrue(cancel_src.exists())
        self.assertFalse((self.dst_dir / "bloqueado_cancelar.xlsx").exists())

        # 3) COPY overwriting a locked destination file -> RETRY after closing succeeds
        copy_src = self.src_dir / "reporte.pdf"
        copy_dst = self.dst_dir / "reporte.pdf"
        copy_src.write_bytes(b"PDF_V2")
        copy_dst.write_bytes(b"PDF_V1")
        h_copy: list[int | None] = [self._open_exclusive_win32_handle(copy_dst)]
        copy_prompts: list[FileLockInfo] = []

        def _release_copy_and_retry(info: FileLockInfo) -> FileLockAction:
            copy_prompts.append(info)
            self._close_win32_handle(h_copy[0])
            h_copy[0] = None
            return FileLockAction.RETRY

        try:
            rep_copy = execute_copy(
                [copy_src],
                self.dst_dir,
                conflict_resolver=lambda _c: ConflictDecision(action=ConflictAction.OVERWRITE),
                lock_resolver=_release_copy_and_retry,
            )
        finally:
            self._close_win32_handle(h_copy[0])

        self.assertFalse(rep_copy.has_errors)
        self.assertEqual(len(copy_prompts), 1)
        self.assertEqual(copy_dst.read_bytes(), b"PDF_V2")

        # 4) Syncer updating a locked destination file -> RETRY after closing succeeds
        sync_left = self.root / "sync_a"
        sync_right = self.root / "sync_b"
        sync_left.mkdir()
        sync_right.mkdir()
        (sync_left / "plan.txt").write_text("actualizado", encoding="utf-8")
        (sync_right / "plan.txt").write_text("viejo", encoding="utf-8")
        now = time.time()
        os.utime(sync_left / "plan.txt", (now, now))
        os.utime(sync_right / "plan.txt", (now - 120, now - 120))

        cmp_res = compare_folder_pairs(
            [FolderPair(str(sync_left), str(sync_right))],
            options=SyncOptions(sync_mode=SyncMode.UPDATE),
            default_included=True,
        )
        h_sync: list[int | None] = [self._open_exclusive_win32_handle(sync_right / "plan.txt")]
        sync_prompts: list[FileLockInfo] = []

        def _release_sync_and_retry(info: FileLockInfo) -> FileLockAction:
            sync_prompts.append(info)
            self._close_win32_handle(h_sync[0])
            h_sync[0] = None
            return FileLockAction.RETRY

        try:
            rep_sync = execute_sync(
                cmp_res.items,
                options=SyncOptions(
                    sync_mode=SyncMode.UPDATE,
                    deletion_mode=DeletionMode.PERMANENT,
                ),
                lock_resolver=_release_sync_and_retry,
            )
        finally:
            self._close_win32_handle(h_sync[0])

        self.assertEqual(rep_sync.errors, [])
        self.assertEqual(len(sync_prompts), 1)
        self.assertEqual((sync_right / "plan.txt").read_text(encoding="utf-8"), "actualizado")

    def test_file_in_use_dialog_buttons_and_decision(self) -> None:
        from PySide6.QtWidgets import QApplication, QPushButton

        from src.features.copiar.ui import FileInUseDialog
        from src.shared.io_engine import FileLockAction, FileLockInfo
        from src.ui.theme import LIGHT_PALETTE

        _app = QApplication.instance() or QApplication([])
        sample = self.src_dir / "presentacion.pptx"
        sample.write_bytes(b"PPTX")
        dlg = FileInUseDialog(
            FileLockInfo(
                path=sample,
                operation="Mover",
                detail="Archivo en uso (Win32 32)",
                locking_processes=("Microsoft PowerPoint",),
                attempt=2,
            ),
            LIGHT_PALETTE,
            False,
        )
        try:
            btns = {b.text(): b for b in dlg.findChildren(QPushButton)}
            self.assertIn("Reintentar", btns)
            self.assertIn("Cancelar", btns)
            btns["Reintentar"].click()
            self.assertEqual(dlg.decision, FileLockAction.RETRY)
        finally:
            dlg.close()


if __name__ == "__main__":
    unittest.main()
