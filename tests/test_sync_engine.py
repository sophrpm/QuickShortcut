"""Unit and performance tests for Syncer scanner, watcher, engine, and profile storage."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.config.models import ActionCategory, ActionType, AppSettings, Shortcut
from src.core.dir_watcher import RealTimeDirectoryWatcher
from src.core.fast_scanner import expand_syncer_macros, iter_dir_fast
from src.core.sync_engine import (
    CompareMode,
    CustomSyncRules,
    DeletionMode,
    FolderPair,
    SyncAction,
    SyncFilter,
    SyncItem,
    SyncMode,
    SyncOptions,
    SyncProfile,
    SyncProfileStorage,
    SymlinkMode,
    VersioningNaming,
    compare_folder_pairs,
    delete_sync_items_now,
    execute_sync,
    parse_time_shifts,
    replan_comparison_items,
)


class TestSyncEngine(unittest.TestCase):
    """Verify Syncer fast Win32 scan, FreeFileSync options, filters, versioning, watcher, and storage."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.left = self.root / "left"
        self.right = self.root / "right"
        self.left.mkdir()
        self.right.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_sync_folders_action_and_preferences_roundtrip(self) -> None:
        self.assertEqual(ActionType.SYNC_FOLDERS.category, ActionCategory.FILES)
        self.assertEqual(ActionType.SYNC_FOLDERS.display_label, "Syncer")
        self.assertFalse(ActionType.SYNC_FOLDERS.requires_target)

        sc = Shortcut(hotkey="Ctrl+Alt+S", action=ActionType.SYNC_FOLDERS)
        restored = Shortcut.from_dict(sc.to_dict())
        self.assertEqual(restored.action, ActionType.SYNC_FOLDERS)
        self.assertEqual(restored.destination, "")

        settings = AppSettings(
            sync_send_to_recycle_bin=False,
            sync_verify_checksum=True,
            sync_parallel_ops=8,
            sync_default_exclusions="*.log; *.tmp",
        )
        reloaded = AppSettings.from_dict(settings.to_dict())
        self.assertFalse(reloaded.sync_send_to_recycle_bin)
        self.assertTrue(reloaded.sync_verify_checksum)
        self.assertEqual(reloaded.sync_parallel_ops, 8)
        self.assertEqual(reloaded.sync_default_exclusions, "*.log; *.tmp")

        # Clamp out-of-range parallel_ops safely
        clamped = AppSettings.from_dict({"sync_parallel_ops": 99})
        self.assertEqual(clamped.sync_parallel_ops, 16)

    def test_fast_scanner_win32_iter_dir(self) -> None:
        (self.left / "alpha.txt").write_bytes(b"12345")
        (self.left / "sub").mkdir()
        entries = {e.name: e for e in iter_dir_fast(str(self.left))}
        self.assertIn("alpha.txt", entries)
        self.assertIn("sub", entries)
        self.assertFalse(entries["alpha.txt"].is_dir)
        self.assertEqual(entries["alpha.txt"].size, 5)
        self.assertTrue(entries["sub"].is_dir)

    def test_macros_and_volume_label_expansion(self) -> None:
        with mock.patch(
            "src.core.fast_scanner.list_volume_labels",
            return_value={"backup": "E:\\"},
        ):
            expanded = expand_syncer_macros(r"[Backup]\Projects\%Date%")
            self.assertTrue(expanded.startswith(r"E:\Projects\20"), f"Got: {expanded}")
            self.assertNotIn("%Date%", expanded)

        expanded_env = expand_syncer_macros(r"%UserProfile%\Docs")
        self.assertNotIn("%UserProfile%", expanded_env)

    def test_mirror_compare_streaming_batches_and_parallel_execute(self) -> None:
        (self.left / "keep.txt").write_text("same", encoding="utf-8")
        (self.right / "keep.txt").write_text("same", encoding="utf-8")
        st = (self.left / "keep.txt").stat()
        os.utime(self.right / "keep.txt", (st.st_atime, st.st_mtime))

        (self.left / "new_dir").mkdir()
        for idx in range(6):
            (self.left / "new_dir" / f"added_{idx}.txt").write_text(
                f"hola mundo {idx}", encoding="utf-8"
            )
        (self.right / "extra.txt").write_text("obsoleto", encoding="utf-8")

        streamed: list[SyncItem] = []
        cmp_res = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            compare_mode=CompareMode.TIME_AND_SIZE,
            sync_mode=SyncMode.MIRROR,
            batch_callback=streamed.extend,
        )
        self.assertEqual(len(streamed), len(cmp_res.items))
        # Default state MUST be unchecked so user explicitly chooses what to sync
        self.assertTrue(all(not it.included for it in cmp_res.items))
        actions = {it.rel_path: it.action for it in cmp_res.items}
        self.assertEqual(actions["keep.txt"], SyncAction.EQUAL)
        self.assertEqual(actions["new_dir"], SyncAction.COPY_RIGHT)
        self.assertEqual(actions["new_dir/added_0.txt"], SyncAction.COPY_RIGHT)
        self.assertEqual(actions["extra.txt"], SyncAction.DELETE_RIGHT)

        for it in cmp_res.items:
            if it.action.is_actionable:
                it.included = True
        report = execute_sync(
            cmp_res.items,
            options=SyncOptions(
                deletion_mode=DeletionMode.PERMANENT,
                parallel_ops=4,
                verify_copied_files=True,
            ),
        )
        self.assertEqual(report.errors, [])
        for idx in range(6):
            self.assertTrue((self.right / "new_dir" / f"added_{idx}.txt").exists())
        self.assertFalse((self.right / "extra.txt").exists())

    def test_dst_time_shift_tolerance(self) -> None:
        self.assertEqual(parse_time_shifts("1, 2:30"), [3600.0, 9000.0])
        lf = self.left / "dst.txt"
        rf = self.right / "dst.txt"
        lf.write_bytes(b"identical-size")
        rf.write_bytes(b"identical-size")
        now = time.time()
        os.utime(lf, (now, now))
        os.utime(rf, (now - 3600, now - 3600))

        cmp_strict = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(
                compare_mode=CompareMode.TIME_AND_SIZE,
                sync_mode=SyncMode.MIRROR,
                ignore_time_shifts="",
            ),
        )
        self.assertEqual(cmp_strict.items[0].action, SyncAction.UPDATE_RIGHT)

        cmp_dst = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(
                compare_mode=CompareMode.TIME_AND_SIZE,
                sync_mode=SyncMode.MIRROR,
                ignore_time_shifts="1",
            ),
        )
        self.assertEqual(cmp_dst.items[0].action, SyncAction.EQUAL)

    def test_content_compare_detects_same_size_different_bytes(self) -> None:
        lf = self.left / "data.bin"
        rf = self.right / "data.bin"
        lf.write_bytes(b"AAAA")
        rf.write_bytes(b"BBBB")
        now = time.time()
        os.utime(lf, (now, now))
        os.utime(rf, (now, now))

        cmp_fast = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            compare_mode=CompareMode.TIME_AND_SIZE,
            sync_mode=SyncMode.MIRROR,
        )
        self.assertEqual(cmp_fast.items[0].action, SyncAction.EQUAL)

        cmp_hash = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            compare_mode=CompareMode.CONTENT,
            sync_mode=SyncMode.MIRROR,
        )
        self.assertEqual(cmp_hash.items[0].action, SyncAction.UPDATE_RIGHT)

    def test_freefilesync_filters_syntax(self) -> None:
        (self.left / "doc.pdf").write_bytes(b"x" * 2048)
        (self.left / "tiny.pdf").write_bytes(b"x" * 100)
        (self.left / "temp.tmp").write_bytes(b"x" * 2048)
        (self.left / "cache").mkdir()
        (self.left / "cache" / "skip.pdf").write_bytes(b"x" * 2048)
        (self.left / "notes.txt").write_bytes(b"x" * 2048)

        # FreeFileSync trailing '\' excludes folder 'cache', '|' or ';' separates patterns
        flt = SyncFilter(
            include_patterns="*.pdf",
            exclude_patterns="*.tmp | \\cache\\",
            min_size_kb=1,
        )
        cmp_res = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            sync_mode=SyncMode.UPDATE,
            sync_filter=flt,
        )
        rels = [it.rel_path for it in cmp_res.items]
        self.assertEqual(rels, ["doc.pdf"])

        # '*:' matches files only (excludes directories)
        flt_files_only = SyncFilter(include_patterns="*:", exclude_patterns="")
        cmp_files = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            sync_mode=SyncMode.UPDATE,
            sync_filter=flt_files_only,
        )
        self.assertTrue(all(not it.is_dir for it in cmp_files.items))

    def test_custom_sync_rules_and_versioning_deletion(self) -> None:
        (self.left / "only_left.txt").write_text("L", encoding="utf-8")
        (self.right / "only_right.txt").write_text("R", encoding="utf-8")

        custom = CustomSyncRules(
            left_only=SyncAction.SKIP,
            right_only=SyncAction.DELETE_RIGHT,
        )
        ver_dir = self.root / "versions"
        opts = SyncOptions(
            sync_mode=SyncMode.CUSTOM,
            custom_rules=custom,
            deletion_mode=DeletionMode.VERSIONING,
            versioning_folder=str(ver_dir),
            versioning_naming=VersioningNaming.TIMESTAMP_FILE,
        )
        cmp_custom = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=opts,
            default_included=True,
        )
        actions = {it.rel_path: it.action for it in cmp_custom.items}
        self.assertEqual(actions["only_left.txt"], SyncAction.SKIP)
        self.assertEqual(actions["only_right.txt"], SyncAction.DELETE_RIGHT)

        rep = execute_sync(cmp_custom.items, options=opts)
        self.assertEqual(rep.errors, [])
        self.assertEqual(rep.versioned, 1)
        self.assertFalse((self.right / "only_right.txt").exists())
        archived = list(ver_dir.rglob("only_right*.txt"))
        self.assertEqual(len(archived), 1)

    def test_two_way_and_move_modes(self) -> None:
        (self.left / "from_left.txt").write_text("L", encoding="utf-8")
        (self.right / "from_right.txt").write_text("R", encoding="utf-8")

        cmp_two = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            sync_mode=SyncMode.TWO_WAY,
            default_included=True,
        )
        execute_sync(cmp_two.items, use_recycle_bin=False)
        self.assertTrue((self.right / "from_left.txt").exists())
        self.assertTrue((self.left / "from_right.txt").exists())

        move_src = self.root / "move_src"
        move_dst = self.root / "move_dst"
        (move_src / "sub").mkdir(parents=True)
        move_dst.mkdir()
        (move_src / "sub" / "payload.txt").write_text("mover", encoding="utf-8")

        cmp_move = compare_folder_pairs(
            [FolderPair(str(move_src), str(move_dst))],
            sync_mode=SyncMode.MOVE_LEFT_TO_RIGHT,
            default_included=True,
        )
        rep = execute_sync(cmp_move.items, use_recycle_bin=False)
        self.assertEqual(rep.errors, [])
        self.assertTrue((move_dst / "sub" / "payload.txt").exists())
        self.assertFalse((move_src / "sub" / "payload.txt").exists())
        self.assertFalse((move_src / "sub").exists())

    def test_profile_storage_has_no_defaults_and_persists_all_options(self) -> None:
        storage = SyncProfileStorage(path=self.root / "syncer_profiles.json")
        self.assertEqual(storage.load(), [])

        prof = SyncProfile(
            name="Respaldo D a E",
            pairs=[FolderPair(r"D:\Docs", r"[Backup]\Docs")],
            options=SyncOptions(
                compare_mode=CompareMode.CONTENT,
                symlink_mode=SymlinkMode.FOLLOW,
                ignore_time_shifts="1",
                sync_mode=SyncMode.CUSTOM,
                custom_rules=CustomSyncRules(
                    left_only=SyncAction.COPY_RIGHT,
                    right_only=SyncAction.SKIP,
                ),
                deletion_mode=DeletionMode.VERSIONING,
                versioning_folder=r"E:\Versions",
                versioning_naming=VersioningNaming.TIMESTAMP_FOLDER,
                parallel_ops=6,
                verify_copied_files=True,
            ),
            sync_filter=SyncFilter(include_patterns="*.docx; *.pdf", exclude_patterns="*.tmp"),
        )
        storage.save([prof])
        loaded = storage.load()
        self.assertEqual(len(loaded), 1)
        got = loaded[0]
        self.assertEqual(got.name, "Respaldo D a E")
        self.assertEqual(got.options.compare_mode, CompareMode.CONTENT)
        self.assertEqual(got.options.symlink_mode, SymlinkMode.FOLLOW)
        self.assertEqual(got.options.ignore_time_shifts, "1")
        self.assertEqual(got.options.sync_mode, SyncMode.CUSTOM)
        self.assertEqual(got.options.custom_rules.right_only, SyncAction.SKIP)
        self.assertEqual(got.options.deletion_mode, DeletionMode.VERSIONING)
        self.assertEqual(got.options.versioning_naming, VersioningNaming.TIMESTAMP_FOLDER)
        self.assertEqual(got.options.parallel_ops, 6)
        self.assertTrue(got.options.verify_copied_files)

    def test_realtime_directory_watcher_detects_change(self) -> None:
        detected = threading.Event()
        idle_fired = threading.Event()
        detected_dirs: list[str] = []

        watcher = RealTimeDirectoryWatcher(
            directories=[str(self.left)],
            idle_seconds=1.0,
            on_idle_trigger=lambda d: idle_fired.set(),
            on_change_detected=lambda d: (detected_dirs.append(d), detected.set()),
        )
        started = watcher.start()
        try:
            self.assertTrue(started)
            time.sleep(0.15)
            (self.left / "live_event.txt").write_text("ping", encoding="utf-8")
            self.assertTrue(detected.wait(timeout=3.0), "Watcher did not detect file creation")
            self.assertTrue(idle_fired.wait(timeout=3.0), "Watcher did not fire idle debounce trigger")
            self.assertTrue(len(detected_dirs) >= 1)
        finally:
            watcher.stop()

    def test_same_name_same_size_different_date_and_tolerance(self) -> None:
        lf = self.left / "report.txt"
        rf = self.right / "report.txt"
        lf.write_bytes(b"12345678")
        rf.write_bytes(b"abcdefgh")  # exact same size (8 bytes)
        now = time.time()
        os.utime(lf, (now, now))
        os.utime(rf, (now - 10.0, now - 10.0))  # 10s older on right

        cmp_left_newer = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(compare_mode=CompareMode.TIME_AND_SIZE, sync_mode=SyncMode.TWO_WAY),
            db_dir=self.root / "db1",
        )
        it = cmp_left_newer.items[0]
        self.assertEqual(it.action, SyncAction.UPDATE_RIGHT)
        self.assertIn("Ruta A más reciente", it.diff_reason)

        # Now make right newer by 10s with same size
        os.utime(rf, (now + 10.0, now + 10.0))
        cmp_right_newer = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(compare_mode=CompareMode.TIME_AND_SIZE, sync_mode=SyncMode.TWO_WAY),
            db_dir=self.root / "db2",
        )
        it2 = cmp_right_newer.items[0]
        self.assertEqual(it2.action, SyncAction.UPDATE_LEFT)
        self.assertIn("Ruta B más reciente", it2.diff_reason)

        # Sub-2s difference (1.0s): EQUAL under default 2.0s FAT32 tolerance, DIFFERENT under 0.0s NTFS exact
        os.utime(rf, (now - 1.0, now - 1.0))
        cmp_fat_tol = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(
                compare_mode=CompareMode.TIME_AND_SIZE,
                sync_mode=SyncMode.MIRROR,
                file_time_tolerance_sec=2.0,
            ),
        )
        self.assertEqual(cmp_fat_tol.items[0].action, SyncAction.EQUAL)

        cmp_ntfs_exact = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(
                compare_mode=CompareMode.TIME_AND_SIZE,
                sync_mode=SyncMode.MIRROR,
                file_time_tolerance_sec=0.0,
            ),
        )
        self.assertEqual(cmp_ntfs_exact.items[0].action, SyncAction.UPDATE_RIGHT)

        # Same date, different size -> CONFLICT in TWO_WAY
        rf.write_bytes(b"different-length-payload")
        os.utime(rf, (now, now))
        cmp_conflict = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(compare_mode=CompareMode.TIME_AND_SIZE, sync_mode=SyncMode.TWO_WAY),
            db_dir=self.root / "db3",
        )
        self.assertEqual(cmp_conflict.items[0].action, SyncAction.CONFLICT)
        self.assertIn("Distinto tamaño", cmp_conflict.items[0].diff_reason)

    def test_two_way_database_propagates_deletions_and_detects_concurrent_conflicts(self) -> None:
        db_dir = self.root / "sync_db"
        opts = SyncOptions(
            compare_mode=CompareMode.TIME_AND_SIZE,
            sync_mode=SyncMode.TWO_WAY,
            deletion_mode=DeletionMode.PERMANENT,
            use_sync_database=True,
            fail_safe_copy=True,
        )
        (self.left / "shared.txt").write_text("v1", encoding="utf-8")
        (self.left / "doc.txt").write_text("base", encoding="utf-8")

        # Initial two-way sync populates both sides and records state DB
        c1 = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=opts,
            db_dir=db_dir,
            default_included=True,
        )
        r1 = execute_sync(c1.items, options=opts, db_dir=db_dir)
        self.assertEqual(r1.errors, [])
        self.assertTrue((self.right / "shared.txt").exists())
        # Verify atomic copy preserved mtime -> immediate re-compare sees EQUAL and zero temp files
        self.assertEqual(list(self.right.glob("~syncer_*.tmp")), [])
        c_check = compare_folder_pairs([FolderPair(str(self.left), str(self.right))], options=opts, db_dir=db_dir)
        self.assertTrue(all(it.action is SyncAction.EQUAL for it in c_check.items))

        # Delete shared.txt on right -> next compare MUST plan DELETE_LEFT (not resurrect it!)
        (self.right / "shared.txt").unlink()
        # Edit doc.txt on BOTH sides -> next compare MUST flag CONFLICT!
        future = time.time() + 10.0
        (self.left / "doc.txt").write_text("left-edit-123", encoding="utf-8")
        (self.right / "doc.txt").write_text("right-edit-4567", encoding="utf-8")
        os.utime(self.left / "doc.txt", (future, future))
        os.utime(self.right / "doc.txt", (future + 5.0, future + 5.0))

        c2 = compare_folder_pairs([FolderPair(str(self.left), str(self.right))], options=opts, db_dir=db_dir)
        by_rel = {it.rel_path: it for it in c2.items}
        self.assertEqual(by_rel["shared.txt"].action, SyncAction.DELETE_LEFT)
        self.assertEqual(by_rel["doc.txt"].action, SyncAction.CONFLICT)
        self.assertIn("ambas rutas", by_rel["doc.txt"].diff_reason)

    def test_replan_in_memory_and_immediate_delete_helper(self) -> None:
        (self.left / "a.txt").write_text("A", encoding="utf-8")
        (self.right / "extra.txt").write_text("E", encoding="utf-8")

        cmp_mirror = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=SyncOptions(sync_mode=SyncMode.MIRROR),
        )
        by_rel = {it.rel_path: it for it in cmp_mirror.items}
        self.assertEqual(by_rel["extra.txt"].action, SyncAction.DELETE_RIGHT)

        # Switching to UPDATE in memory changes DELETE_RIGHT -> SKIP without rescanning
        replan_comparison_items(cmp_mirror.items, SyncOptions(sync_mode=SyncMode.UPDATE))
        self.assertEqual(by_rel["extra.txt"].action, SyncAction.SKIP)

        # Direct right-click delete helper deletes only the requested side cleanly
        deleted, errs = delete_sync_items_now(
            [by_rel["extra.txt"]],
            side="right",
            options=SyncOptions(deletion_mode=DeletionMode.PERMANENT),
        )
        self.assertEqual(deleted, 1)
        self.assertEqual(errs, [])
        self.assertFalse((self.right / "extra.txt").exists())
        self.assertFalse(by_rel["extra.txt"].right_exists)

    def test_win32_fast_copy_large_file_readonly_overwrite_and_mtime(self) -> None:
        # 5 MB file exercises kernel32.CopyFileExW path; small file exercises CopyFileW + readonly overwrite
        big_src = self.left / "big.bin"
        big_src.write_bytes(b"Z" * (5 * 1024 * 1024))
        ro_src = self.left / "readonly.txt"
        ro_dst = self.right / "readonly.txt"
        ro_src.write_text("new-content-version", encoding="utf-8")
        ro_dst.write_text("old", encoding="utf-8")
        os.chmod(ro_dst, 0o444)  # read-only destination file

        opts = SyncOptions(
            compare_mode=CompareMode.TIME_AND_SIZE,
            sync_mode=SyncMode.MIRROR,
            fail_safe_copy=True,
            parallel_ops=4,
        )
        cmp1 = compare_folder_pairs(
            [FolderPair(str(self.left), str(self.right))],
            options=opts,
            default_included=True,
        )
        progress_events: list[float] = []
        rep = execute_sync(
            cmp1.items,
            options=opts,
            progress_callback=lambda p: progress_events.append(p.speed_bps),
        )
        self.assertEqual(rep.errors, [])
        self.assertEqual((self.right / "big.bin").stat().st_size, 5 * 1024 * 1024)
        self.assertEqual(ro_dst.read_text(encoding="utf-8"), "new-content-version")
        self.assertTrue(any(s > 0 for s in progress_events))

        # Immediate re-compare must see EQUAL (exact timestamp preserved by native CopyFileW/CopyFileExW)
        cmp2 = compare_folder_pairs([FolderPair(str(self.left), str(self.right))], options=opts)
        self.assertTrue(all(it.action is SyncAction.EQUAL for it in cmp2.items))


if __name__ == "__main__":
    unittest.main()
