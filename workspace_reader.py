"""Path validation for the read-only workspace: one set of rules for the file tree, the file
preview and the assistant's reads."""

import os
import stat
from contextlib import contextmanager
from pathlib import Path, PureWindowsPath


_TEXT_SUFFIXES = frozenset({
    ".c", ".cpp", ".cs", ".css", ".go", ".h", ".hpp", ".html", ".java",
    ".js", ".json", ".jsx", ".md", ".py", ".pyw", ".rs", ".sql", ".toml",
    ".ts", ".tsx", ".txt", ".yaml", ".yml",
})
_PRIVATE_NAMES = frozenset({
    ".aws", ".azure", ".claude", ".docker", ".git", ".gnupg", ".kube", ".ssh",
    "credentials", "secrets", "id_dsa", "id_ecdsa", "id_ed25519", "id_rsa",
    "service-account", "service_account",
})
# Config and data files whose names mention a secret are excluded. Source files such
# as tokenizer.py or password_reset.py stay readable: a coding assistant needs them.
_SECRET_WORDS = ("secret", "token", "credential", "password")
_DATA_SUFFIXES = frozenset({
    ".cfg", ".conf", ".config", ".crt", ".env", ".ini", ".json", ".key", ".p12",
    ".pem", ".pfx", ".properties", ".toml", ".txt", ".xml", ".yaml", ".yml",
})


class WorkspaceRefusal(ValueError):
    """A file the rules refuse. kind is "blocked" (excluded or a link), "binary", "too_large" or
    "changed" (replaced or moved while being opened).

    The message is the assistant's own error text; the preview words its own from kind.
    """

    def __init__(self, kind, message, size=None):
        super().__init__(message)
        self.kind, self.size = kind, size


def _private_name(name):
    name = name.casefold()
    return name.startswith(".env") or name in _PRIVATE_NAMES or (
        PureWindowsPath(name).stem in _PRIVATE_NAMES
    ) or (
        PureWindowsPath(name).suffix in _DATA_SUFFIXES and any(word in name for word in _SECRET_WORDS)
    )


def _private_path(parts):
    """Excluded names anywhere in the path, and the GitHub CLI's token folder."""
    folded = [part.casefold() for part in parts]
    return any(_private_name(part) for part in parts) or any(
        parent == ".config" and child == "gh" for parent, child in zip(folded, folded[1:])
    )


def _relative_path(relative, *, allow_root=False):
    if allow_root and relative == ".":
        return PureWindowsPath(".")
    if not isinstance(relative, str) or not relative or ":" in relative:
        raise ValueError("Choose a relative file path inside the workspace.")
    path = PureWindowsPath(relative)
    if path.anchor or not path.parts or any(
        part == ".." or part.endswith((" ", ".")) or path_part.is_reserved()
        for part in path.parts
        for path_part in (PureWindowsPath(part),)
    ):
        raise ValueError("Choose a relative file path inside the workspace.")
    if _private_path(path.parts):
        raise WorkspaceRefusal("blocked", "This file is excluded from workspace access.")
    return path


def _is_link(metadata):
    attributes = getattr(metadata, "st_file_attributes", 0)
    return stat.S_ISLNK(metadata.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _checked_path(root, path):
    candidate = root
    metadata = root.lstat()
    for part in path.parts:
        candidate /= part
        metadata = candidate.lstat()
        if _is_link(metadata):
            raise WorkspaceRefusal("blocked", "Workspace links and reparse points are excluded.")
    if not candidate.resolve(strict=True).is_relative_to(root):
        raise ValueError("Choose a path inside the workspace.")
    return candidate, metadata


_PERSONAL_FOLDERS = ("Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music")
# Windows known-folder ids for the same folders and the OneDrive root, which may be moved elsewhere.
_KNOWN_FOLDER_IDS = (
    "B4BFCC3A-DB2C-424C-B029-7FE99A87C641", "FDD39AD0-238F-46AF-ADB4-6C85480369C7",
    "374DE290-123F-4565-9164-39C4925E467B", "33E28130-4E1E-4676-835A-98395C3BC3BB",
    "18989B1D-99B5-455B-841C-AB7C74E4DDFC", "4BD8D571-6D19-48D3-BE97-422220080E43",
    "A52BBA46-E9E1-435F-B3D9-28DAA648C0F6",
)


def _known_folders():
    """Where Windows says the personal folders are. Empty if it can't say."""
    if os.name != "nt":
        return []
    import ctypes
    import uuid
    from ctypes import wintypes

    get_path = ctypes.WinDLL("shell32").SHGetKnownFolderPath
    get_path.argtypes = (ctypes.c_char_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p))
    get_path.restype = ctypes.c_long
    free = ctypes.WinDLL("ole32").CoTaskMemFree
    free.argtypes = (ctypes.c_void_p,)
    found = []
    for identifier in _KNOWN_FOLDER_IDS:
        path = ctypes.c_wchar_p()
        if get_path(uuid.UUID(identifier).bytes_le, 0, None, ctypes.byref(path)) == 0 and path.value:
            found.append(Path(path.value))
        if path.value is not None:
            free(ctypes.cast(path, ctypes.c_void_p))
    return found


def _personal_folders(profile):
    """The profile's Desktop, Documents and similar folders, and the OneDrive root, wherever they are."""
    roots = [profile] + [Path(os.environ[name]) for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
                         if os.environ.get(name)]
    folders = [root / name for root in roots for name in _PERSONAL_FOLDERS] + roots[1:]
    try:
        folders += _known_folders()
    except (OSError, AttributeError, ValueError):
        pass
    return {folder.resolve() for folder in folders}


def broad_workspace_reason(folder, profile=None, personal=None):
    """Why a resolved folder is too broad to approve as a workspace, or None."""
    folder = Path(folder)
    if folder.parent == folder:
        return "A drive or network share root is too broad. Choose a project folder."
    profile = Path(profile if profile is not None else Path.home()).resolve()
    if folder == profile or folder in profile.parents:
        return "Your user folder, or a folder that contains it, is too broad. Choose a project folder."
    if folder in (personal if personal is not None else _personal_folders(profile)):
        return ("A personal folder such as Documents, Downloads or OneDrive is too broad. "
                "Choose a project folder inside it.")
    return None


def validate_workspace_file(workspace, relative):
    """Return a checked file path. A caller must also validate the opened file."""
    path = _relative_path(relative)
    if path.suffix.casefold() not in _TEXT_SUFFIXES:
        raise WorkspaceRefusal("binary", "Choose a supported text or source file.")
    candidate, metadata = _checked_path(Path(workspace).resolve(strict=True), path)
    if not stat.S_ISREG(metadata.st_mode):
        raise ValueError("Choose a regular file inside the workspace.")
    return candidate


_MAX_FILE_BYTES = 256 * 1024
_MAX_EXCERPT_LINES = 80
_MAX_EXCERPT_CHARS = 12_000


def _opened_path(stream):
    """Resolve the Windows file handle itself, independently of the input path."""
    import msvcrt

    return _windows_handle_path(msvcrt.get_osfhandle(stream.fileno()))


def _windows_handle_path(handle):
    import ctypes
    from ctypes import wintypes

    get_path = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
    get_path.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
    get_path.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = get_path(handle, buffer, len(buffer), 0)
    if not 0 < length < len(buffer):
        raise ValueError("Could not verify the opened workspace file.")
    name = buffer.value
    prefix = "\\\\?\\"
    if name.startswith(prefix + "UNC\\"):
        name = "\\\\" + name[len(prefix + "UNC\\"):]
    elif name.startswith(prefix):
        name = name[len(prefix):]
    return Path(name)


def _read_text(workspace, relative):
    """The whole checked file as lines, and its size. Shared by the assistant's reads and the preview.

    The opened file is verified to be the checked one. Refusals are WorkspaceRefusal.
    """
    raw = read_workspace_bytes(workspace, relative)
    try:
        lines = raw.decode("utf-8-sig").split("\n")
    except UnicodeDecodeError as error:
        raise WorkspaceRefusal("binary", "Choose a UTF-8 text or source file.") from error
    if lines[-1] == "":
        lines.pop()
    return [line.removesuffix("\r") for line in lines], len(raw)


def read_workspace_bytes(workspace, relative):
    """The whole checked file's bytes (up to 256 KiB, no NUL bytes), for reading and for edits.

    The opened file is verified to be the checked one. Refusals are WorkspaceRefusal.
    """
    candidate = validate_workspace_file(workspace, relative)
    before = candidate.lstat()
    with candidate.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        # A hard link (or anything but a plain file) is checked first and on its own, so it can
        # never be reported as "changed".
        if not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1:
            raise WorkspaceRefusal("blocked", "Could not verify the opened workspace file.")
        if (
            not os.path.samestat(before, opened)
            or (os.name == "nt" and _opened_path(stream) != candidate)
            or validate_workspace_file(workspace, relative) != candidate
            or not os.path.samestat(candidate.lstat(), opened)
        ):
            # The file was replaced or moved between the check and the open.
            raise WorkspaceRefusal("changed", "Could not verify the opened workspace file.")
        if opened.st_size > _MAX_FILE_BYTES:
            raise WorkspaceRefusal("too_large", "This file exceeds the 256 KiB workspace read limit.", opened.st_size)
        raw = stream.read(_MAX_FILE_BYTES + 1)
    if len(raw) > _MAX_FILE_BYTES:
        raise WorkspaceRefusal("too_large", "This file exceeds the 256 KiB workspace read limit.", len(raw))
    if b"\0" in raw:
        raise WorkspaceRefusal("binary", "Choose a UTF-8 text or source file.")
    return raw


def read_workspace_excerpt(workspace, relative, start_line=1, end_line=None):
    """Return a bounded UTF-8 excerpt with its actual inclusive line range."""
    if end_line is None and type(start_line) is int:
        end_line = start_line + _MAX_EXCERPT_LINES - 1
    if (
        type(start_line) is not int or type(end_line) is not int
        or not 1 <= start_line <= end_line < start_line + _MAX_EXCERPT_LINES
    ):
        raise ValueError("Choose a range of up to 80 lines.")
    lines, _ = _read_text(workspace, relative)
    selected = lines[start_line - 1:end_line]
    if not selected:
        raise ValueError("The requested lines are outside the file.")
    excerpt = "\n".join(selected)
    if len(excerpt) > _MAX_EXCERPT_CHARS:
        raise ValueError("This excerpt exceeds the character limit. Request fewer lines.")
    return {"path": PureWindowsPath(relative).as_posix(), "start_line": start_line,
            "end_line": start_line + len(selected) - 1, "text": excerpt}


PREVIEW_LINES = 400


def estimate_tokens(text):
    """A deliberately high token estimate: characters ÷ 3, rounded up. ÷ 4 undercounts code."""
    return -(-len(text) // 3)


def _read_text_with_preview_messages(workspace, relative):
    """Use the same file checks and refusal messages for previews and attachments."""
    try:
        return _read_text(workspace, relative)
    except WorkspaceRefusal as refusal:
        name = PureWindowsPath(relative).name
        message = {
            "blocked": f"This file can't be shown. {name} is excluded from workspace access to protect secrets. "
                       "It isn't previewed or read by the assistant.",
            "binary": f"Not a text file. {name} is binary, so there's nothing to preview. "
                      "The assistant can't read it either.",
            "too_large": f"Too large to preview. {name} is {(refusal.size or 0) / 1e6:.1f} MB. "
                         "Files over 256 KiB aren't previewed or read by the assistant.",
            "changed": "This file changed while it was being read. Try again.",
        }[refusal.kind]
        raise WorkspaceRefusal(refusal.kind, message, refusal.size) from None
    except FileNotFoundError:
        raise WorkspaceRefusal("missing", "This file is no longer in the folder.") from None


def read_workspace_attachment(workspace, relative, start_line, end_line):
    """Read the exact range selected by the user before checking model context fit."""
    if type(start_line) is not int or type(end_line) is not int or not 1 <= start_line <= end_line:
        raise ValueError("Choose a range inside the file.")
    lines, _ = _read_text_with_preview_messages(workspace, relative)
    if end_line > len(lines):
        raise ValueError("The requested lines are outside the file.")
    return {"path": PureWindowsPath(relative).as_posix(), "start_line": start_line,
            "end_line": end_line, "text": "\n".join(lines[start_line - 1:end_line])}


def preview_workspace_file(workspace, relative, start_line=1):
    """One page of a file for the read-only preview, under exactly the assistant's read rules.

    Returns kind "text" with up to PREVIEW_LINES lines and token estimates, or kind "blocked",
    "binary", "too_large", "changed" or "missing" with the message the page shows and nothing from
    the file. A path outside the workspace, or a line outside the file, raises ValueError.
    """
    if type(start_line) is not int or start_line < 1:
        raise ValueError("Choose a line inside the file.")
    try:
        lines, size = _read_text_with_preview_messages(workspace, relative)
    except WorkspaceRefusal as refusal:
        return {"kind": refusal.kind, "path": PureWindowsPath(relative).as_posix(),
                "message": str(refusal)}
    if start_line > max(len(lines), 1):
        raise ValueError("The requested lines are outside the file.")
    shown = lines[start_line - 1:start_line - 1 + PREVIEW_LINES]
    return {"kind": "text", "path": PureWindowsPath(relative).as_posix(), "message": None,
            "start_line": start_line, "end_line": start_line + len(shown) - 1, "total_lines": len(lines),
            "size": size, "lines": shown, "file_tokens": estimate_tokens("\n".join(lines)),
            "shown_tokens": estimate_tokens("\n".join(shown))}


_MAX_DIRECTORY_ENTRIES = 100
_MAX_ENTRIES_SCANNED = 1000


@contextmanager
def _directory_names(directory):
    if os.name != "nt":
        with os.scandir(directory) as children:
            yield (child.name for child in children)
        return

    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_directory = kernel.CreateFileW
    open_directory.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    open_directory.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    read = kernel.GetFileInformationByHandleEx
    read.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    read.restype = wintypes.BOOL
    # FILE_LIST_DIRECTORY, share read/write, OPEN_EXISTING, BACKUP_SEMANTICS.
    handle = open_directory(str(directory), 1, 3, None, 3, 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())

    def names():
        buffer = ctypes.create_string_buffer(16384)
        # FILE_ID_BOTH_DIR_INFO uses byte offsets 0, 60 and 104 for these fields.
        while read(handle, 10, buffer, len(buffer)):
            offset = 0
            while True:
                next_offset = wintypes.DWORD.from_buffer(buffer, offset).value
                name_bytes = wintypes.DWORD.from_buffer(buffer, offset + 60).value
                first = offset + 104
                if name_bytes % 2 or first + name_bytes > len(buffer):
                    raise ValueError("Could not read the workspace directory entries.")
                name = buffer[first:first + name_bytes].decode("utf-16-le")
                if name not in (".", ".."):
                    yield name
                if not next_offset:
                    break
                offset += next_offset
                if offset + 104 > len(buffer):
                    raise ValueError("Could not read the workspace directory entries.")
        error = ctypes.get_last_error()
        if error != 18:  # ERROR_NO_MORE_FILES
            raise ctypes.WinError(error)

    try:
        if _windows_handle_path(handle) != directory:
            raise ValueError("Could not verify the opened workspace directory.")
        yield names()
    finally:
        close(handle)


def list_workspace_directory(workspace, relative="."):
    """List one directory, with limits on both returned and inspected entries."""
    path = _relative_path(relative, allow_root=True)
    root = Path(workspace).resolve(strict=True)
    directory, before = _checked_path(root, path)
    if not stat.S_ISDIR(before.st_mode):
        raise ValueError("Choose a directory inside the workspace.")
    entries = []
    incomplete = False
    with _directory_names(directory) as children:
        for number, name in enumerate(children, start=1):
            if number > _MAX_ENTRIES_SCANNED:
                incomplete = True
                break
            try:
                # The whole path is checked, so .config/gh is hidden when listing .config.
                child_path = _relative_path(str(path / name))
                metadata = (directory / name).lstat()
            except (OSError, ValueError):
                continue
            if _is_link(metadata):
                continue
            if stat.S_ISDIR(metadata.st_mode):
                kind = "directory"
            elif (
                stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1
                and child_path.suffix.casefold() in _TEXT_SUFFIXES
            ):
                kind = "file"
            else:
                continue
            if len(entries) == _MAX_DIRECTORY_ENTRIES:
                incomplete = True
                break
            entries.append({"name": name, "kind": kind})
    checked, after = _checked_path(root, path)
    if checked != directory or not os.path.samestat(before, after):
        raise ValueError("The workspace directory changed while listing it.")
    entries.sort(key=lambda entry: (entry["kind"], entry["name"].casefold()))
    return {"path": path.as_posix(), "entries": entries, "incomplete": incomplete}
