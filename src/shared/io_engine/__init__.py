"""Public API for the QuickShortcut shared high-speed Win32 I/O engine."""

from src.shared.io_engine.fast_scanner import (
    FastFileEntry,
    expand_syncer_macros,
    get_device_root,
    iter_dir_fast,
    list_volume_labels,
)
from src.shared.io_engine.formatting import (
    format_bytes,
    format_duration,
    format_speed,
    to_long_path,
    to_win32_extended_path,
)
from src.shared.io_engine.progress import (
    PROGRESS_EMIT_INTERVAL_SEC,
    ProgressTracker,
    TransferProgress,
)
from src.shared.io_engine.transfer_scheduler import (
    DEFAULT_MAX_WORKERS,
    LARGE_STREAM_MAX_WORKERS,
    SMALL_WORKER_CHUNK_SIZE,
    TieredBatchResult,
    run_tiered_batch,
)
from src.shared.io_engine.unbuffered_copy import (
    DEFAULT_IO_CONFIG,
    FALLBACK_STREAM_BUFFER_BYTES,
    LARGE_FILE_THRESHOLD_BYTES,
    UNBUFFERED_BUFFER_BYTES,
    FastIOConfig,
    copy_file_unbuffered_pipelined,
    fast_copy_file,
    fast_delete_file,
    fast_move_file,
)
from src.shared.io_engine.win32_api import (
    KERNEL32,
    IOTransferCancelledError,
    clear_readonly_attribute,
    get_sector_alignment,
    map_win32_error,
)

__all__ = [
    "DEFAULT_IO_CONFIG",
    "DEFAULT_MAX_WORKERS",
    "FALLBACK_STREAM_BUFFER_BYTES",
    "KERNEL32",
    "LARGE_FILE_THRESHOLD_BYTES",
    "LARGE_STREAM_MAX_WORKERS",
    "PROGRESS_EMIT_INTERVAL_SEC",
    "SMALL_WORKER_CHUNK_SIZE",
    "UNBUFFERED_BUFFER_BYTES",
    "FastFileEntry",
    "FastIOConfig",
    "IOTransferCancelledError",
    "ProgressTracker",
    "TieredBatchResult",
    "TransferProgress",
    "clear_readonly_attribute",
    "copy_file_unbuffered_pipelined",
    "expand_syncer_macros",
    "fast_copy_file",
    "fast_delete_file",
    "fast_move_file",
    "format_bytes",
    "format_duration",
    "format_speed",
    "get_device_root",
    "get_sector_alignment",
    "iter_dir_fast",
    "list_volume_labels",
    "map_win32_error",
    "run_tiered_batch",
    "to_long_path",
    "to_win32_extended_path",
]
