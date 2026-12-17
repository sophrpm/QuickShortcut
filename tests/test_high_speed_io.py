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

    def test_version_is_1_1_2(self) -> None:
        from src.core.legal_texts import TERMS_AND_CONDITIONS_TEXT

        self.assertEqual(__version__, "1.1.2")
        self.assertIn("QuickShortcut v1.1.2", TERMS_AND_CONDITIONS_TEXT)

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

    def test_copy_conflict_folder_merge_and_same_file_guard(self) -> None:
        src_folder = self.src_dir / "Proyecto"
        dst_folder = self.dst_dir / "Proyecto"
        src_folder.mkdir()
        dst_folder.mkdir()
        (src_folder / "shared.txt").write_text("nuevo", encoding="utf-8")
        (src_folder / "only_src.txt").write_text("extra", encoding="utf-8")
        (dst_folder / "shared.txt").write_text("viejo", encoding="utf-8")
        (dst_folder / "only_dst.txt").write_text("conservar", encoding="utf-8")

        report = execute_copy(
            [src_folder],
            self.dst_dir,
            conflict_resolver=lambda _info: ConflictDecision(
                action=ConflictAction.OVERWRITE, apply_to_all=True
            ),
        )
        self.assertFalse(report.has_errors)
        self.assertEqual((dst_folder / "shared.txt").read_text(encoding="utf-8"), "nuevo")
        self.assertEqual((dst_folder / "only_src.txt").read_text(encoding="utf-8"), "extra")
        self.assertEqual((dst_folder / "only_dst.txt").read_text(encoding="utf-8"), "conservar")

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
        from src.features.copiar.ui import FileConflictDialog
        from src.features.syncer.ui import SyncerWindow, _SyncOptionsDialog
        from src.ui.components import ActionConfirmationDialog, CreateFolderDialog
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
                cf = CreateFolderDialog(td, DARK_PALETTE, True)
                pd = TransferProgressDialog(
                    ActionType.COPY, td, td, 2, threading.Event(), DARK_PALETTE, True
                )
                sw = SyncerWindow(DARK_PALETTE, True, AppSettings())
                od = _SyncOptionsDialog(SyncOptions(), DARK_PALETTE, True)
                self.assertEqual(qm._window._brand_sub.text(), f"QuickShortcut v{__version__}")
                self.assertIn(f"v{__version__}", qm._window.windowTitle())
                self.assertIn(f"v{__version__}", sw.windowTitle())
                qt_app.processEvents()
                for dlg in (sd, cd, fc, cf, pd, od, sw):
                    dlg.close()
                qm._window.allow_close()
                qm._window.close()
            finally:
                if old_appdata is None:
                    os.environ.pop("APPDATA", None)
                else:
                    os.environ["APPDATA"] = old_appdata


if __name__ == "__main__":
    unittest.main()
