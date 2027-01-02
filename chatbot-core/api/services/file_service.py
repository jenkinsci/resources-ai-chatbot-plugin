"""
File service layer responsible for processing uploaded files.

Handles extraction of text content from various file types including:
- Text files (.txt, .log, .md, .json, .xml, .yaml, .yml)
- Code files (.py, .js, .ts, .java, .groovy, etc.)
- Images (using base64 encoding for LLM vision models)
"""

import base64
import codecs
import mimetypes
import re
from typing import Tuple, Optional
from pathlib import Path

try:
    import magic
    MAGIC_AVAILABLE = True
except ImportError:
    MAGIC_AVAILABLE = False

from api.tools.log_parser import is_pasted_build_log, shorten_log
from utils import LoggerFactory

logger = LoggerFactory.instance().get_logger("api")

# Magic byte signatures for common file types
# Used as fallback when python-magic is not available
MAGIC_SIGNATURES = {
    b'\x89PNG\r\n\x1a\n': 'image/png',
    b'\xff\xd8\xff': 'image/jpeg',
    b'GIF87a': 'image/gif',
    b'GIF89a': 'image/gif',
    b'RIFF': 'image/webp',  # WebP starts with RIFF, need additional check
    b'BM': 'image/bmp',
}

# Supported text-based file extensions
TEXT_EXTENSIONS = {
    ".txt", ".log", ".md", ".json", ".xml", ".yaml", ".yml",
    ".py", ".js", ".ts", ".tsx", ".java", ".groovy", ".sh",
    ".bash", ".zsh", ".ps1", ".bat", ".cmd", ".csv", ".html",
    ".css", ".scss", ".less", ".sql", ".rb", ".go", ".rs",
    ".c", ".cpp", ".h", ".hpp", ".cs", ".swift", ".kt",
    ".jenkinsfile", ".dockerfile", ".properties", ".ini", ".cfg",
    ".conf", ".toml", ".gradle", ".pom", ".env", ".gitignore",
    ".dockerignore", ".editorconfig", ".eslintrc", ".prettierrc"
}

# Supported image extensions
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}

# Maximum file size in bytes (5 MB for text, 10 MB for images)
MAX_TEXT_FILE_SIZE = 5 * 1024 * 1024
MAX_IMAGE_FILE_SIZE = 10 * 1024 * 1024

# Maximum text content length to include in context
MAX_TEXT_CONTENT_LENGTH = 10000

# Filename validation limits and disallowed characters
MAX_FILENAME_LENGTH = 255
ASCII_CONTROL_MAX = 0x1F
C1_CONTROL_MIN = 0x7F
C1_CONTROL_MAX = 0x9F
FORBIDDEN_FILENAME_CHARS = '<>"/\\'


class FileProcessingError(Exception):
    """Custom exception for file processing errors."""


def validate_filename(filename: str) -> None:
    """
    Validates that an uploaded filename is safe to enter into prompts
    and persist in chat memory.
    
    Error messages are intentionally generic
    and never include raw filename to avoid leaking attacker input.

    Args:
        filename: The name of the file.

    Raises:
        FileProcessingError: If the filename is unsafe.
    """
    if not filename:
        raise FileProcessingError("Invalid filename: filename must not be empty.")

    if len(filename) > MAX_FILENAME_LENGTH:
        raise FileProcessingError(
            "Invalid filename: filename exceeds the maximum length of "
            f"{MAX_FILENAME_LENGTH} characters."
        )

    for char in filename:
        code = ord(char)
        if code <= ASCII_CONTROL_MAX or C1_CONTROL_MIN <= code <= C1_CONTROL_MAX:
            raise FileProcessingError(
                "Invalid filename: control characters are not allowed."
            )
        if char in FORBIDDEN_FILENAME_CHARS:
            raise FileProcessingError(
                "Invalid filename: forbidden characters are not allowed."
            )


def get_file_extension(filename: str) -> str:
    """
    Extracts the file extension from a filename.

    Args:
        filename: The name of the file.

    Returns:
        str: The lowercase file extension including the dot (e.g., ".txt").
    """
    return Path(filename).suffix.lower()


def is_text_file(filename: str) -> bool:
    """
    Checks if a file is a supported text-based file.

    Args:
        filename: The name of the file.

    Returns:
        bool: True if the file is a text-based file, False otherwise.
    """
    ext = get_file_extension(filename)
    base_name = Path(filename).name.lower()

    # Known text files without extension
    known_text_files = {
        "jenkinsfile", "dockerfile", "makefile", "readme", "license",
        ".env", ".gitignore", ".dockerignore", ".editorconfig",
        ".eslintrc", ".prettierrc", ".babelrc", ".npmrc"
    }

    # Check if extension is supported or if it's a known text file
    if ext in TEXT_EXTENSIONS:
        return True

    # Handle hidden files (starting with .)
    if base_name.startswith(".") and not ext:
        return True

    return base_name in known_text_files


def is_image_file(filename: str) -> bool:
    """
    Checks if a file is a supported image file.

    Args:
        filename: The name of the file.

    Returns:
        bool: True if the file is an image file, False otherwise.
    """
    return get_file_extension(filename) in IMAGE_EXTENSIONS


def is_supported_file(filename: str) -> bool:
    """
    Checks if a file type is supported for upload.

    Args:
        filename: The name of the file.

    Returns:
        bool: True if the file type is supported, False otherwise.
    """
    return is_text_file(filename) or is_image_file(filename)


def validate_file_size(content: bytes, filename: str) -> None:
    """
    Validates that a file doesn't exceed size limits.

    Args:
        content: The file content as bytes.
        filename: The name of the file.

    Raises:
        FileProcessingError: If the file exceeds size limits.
    """
    max_size = MAX_IMAGE_FILE_SIZE if is_image_file(filename) else MAX_TEXT_FILE_SIZE

    if len(content) > max_size:
        max_mb = max_size / (1024 * 1024)
        raise FileProcessingError(
            f"File '{filename}' exceeds maximum size of {max_mb:.1f} MB"
        )


def detect_mime_type_from_content(content: bytes) -> Optional[str]:
    """
    Detects MIME type from file content using magic bytes.

    Prioritizes our own magic byte signatures for common image formats
    to ensure consistent behavior across different environments.
    Falls back to python-magic for other file types.

    Args:
        content: The file content as bytes.

    Returns:
        Optional[str]: Detected MIME type or None if undetectable.
    """
    if not content:
        return None

    # First, check our magic byte signatures for known image formats
    # This ensures consistent behavior across different environments
    for signature, mime_type in MAGIC_SIGNATURES.items():
        if content.startswith(signature):
            # Special handling for WebP (RIFF header + WEBP)
            if signature == b'RIFF' and len(content) > 12:
                if content[8:12] == b'WEBP':
                    return 'image/webp'
                continue
            return mime_type

    # Fall back to python-magic for other file types (e.g., executables)
    if MAGIC_AVAILABLE:
        try:
            mime = magic.from_buffer(content, mime=True)
            return mime
        except (ValueError, TypeError) as exc:
            logger.warning("Magic detection failed: %s", exc)

    return None


def validate_file_content_type(content: bytes, filename: str) -> None:
    """
    Validates that file content matches its claimed extension.

    This is a security measure to prevent malicious files from being
    disguised with fake extensions.

    Args:
        content: The file content as bytes.
        filename: The name of the file.

    Raises:
        FileProcessingError: If content doesn't match extension.
    """
    if is_image_file(filename):
        # For images, verify magic bytes match expected image type
        detected_mime = detect_mime_type_from_content(content)
        expected_ext = get_file_extension(filename)

        # Map extensions to expected MIME types
        ext_to_mime = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.gif': 'image/gif',
            '.webp': 'image/webp',
            '.bmp': 'image/bmp',
        }

        expected_mime = ext_to_mime.get(expected_ext)

        if detected_mime and expected_mime:
            # Allow jpeg variations
            if detected_mime in ('image/jpeg', 'image/jpg') and \
               expected_mime in ('image/jpeg', 'image/jpg'):
                return

            if detected_mime != expected_mime:
                logger.warning(
                    "File content mismatch for '%s': detected %s, expected %s",
                    filename, detected_mime, expected_mime
                )
                raise FileProcessingError(
                    f"File '{filename}' content does not match its extension. "
                    f"Expected {expected_mime}, detected {detected_mime}."
                )
    elif is_text_file(filename):
        # For text files, verify it's not actually a binary/executable
        detected_mime = detect_mime_type_from_content(content)

        # List of dangerous MIME types that should never be accepted as text
        dangerous_mimes = {
            'application/x-executable',
            'application/x-msdos-program',
            'application/x-msdownload',
            'application/x-sharedlib',
            'application/x-pie-executable',
        }

        if detected_mime in dangerous_mimes:
            logger.warning(
                "Dangerous file disguised as text: '%s' (detected: %s)",
                filename, detected_mime
            )
            raise FileProcessingError(
                f"File '{filename}' appears to be an executable, not a text file."
            )


def process_text_file(content: bytes, filename: str) -> str:
    """
    Processes a text file and extracts its content.

    Args:
        content: The file content as bytes.
        filename: The name of the file.

    Returns:
        str: The extracted text content. A long log is reduced to its errors
        and its end, any other long text is truncated.

    Raises:
        FileProcessingError: If the file cannot be decoded.
    """
    # UTF-16 only with a BOM; otherwise any even-length bytes decode as it.
    # utf-8-sig drops a leading UTF-8 BOM.
    encodings = ["utf-8-sig", "cp1252", "latin-1"]
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encodings.insert(1, "utf-16")

    text_content = None
    for encoding in encodings:
        try:
            text_content = content.decode(encoding)
            break
        except (UnicodeDecodeError, LookupError):
            continue

    if text_content is None:
        raise FileProcessingError(
            f"Could not decode file '{filename}'. Unsupported encoding."
        )

    # Shorten if too long
    if len(text_content) > MAX_TEXT_CONTENT_LENGTH:
        logger.warning(
            "File '%s' has %d characters and is shortened to at most %d",
            filename, len(text_content), MAX_TEXT_CONTENT_LENGTH
        )
        if _is_log(text_content, filename):
            text_content = shorten_log(text_content, MAX_TEXT_CONTENT_LENGTH)
        else:
            text_content = text_content[:MAX_TEXT_CONTENT_LENGTH] + "\n... [truncated]"

    return text_content


def _is_log(text: str, filename: str) -> bool:
    """Tell a log from other files. A script can contain "[ERROR]" too."""
    extension = get_file_extension(filename)
    return extension == ".log" or (extension == ".txt" and is_pasted_build_log(text))


def process_image_file(content: bytes, filename: str) -> Tuple[str, str]:
    """
    Processes an image file and returns base64 encoding.

    Args:
        content: The file content as bytes.
        filename: The name of the file.

    Returns:
        Tuple[str, str]: A tuple of (base64_encoded_content, mime_type).

    Raises:
        FileProcessingError: If MIME type cannot be determined.
    """
    mime_type, _ = mimetypes.guess_type(filename)
    if mime_type is None:
        ext = get_file_extension(filename)
        mime_map = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".webp": "image/webp",
            ".bmp": "image/bmp"
        }
        mime_type = mime_map.get(ext)

        if mime_type is None:
            raise FileProcessingError(
                f"Cannot determine MIME type for image '{filename}'. "
                f"Unsupported or unrecognized image format."
            )

    base64_content = base64.b64encode(content).decode("utf-8")

    return base64_content, mime_type


def process_uploaded_file(content: bytes, filename: str) -> dict:
    """
    Processes an uploaded file and extracts relevant information.

    Args:
        content: The file content as bytes.
        filename: The name of the file.

    Returns:
        dict: A dictionary containing processed file information:
            - filename: Original filename
            - type: "text" or "image"
            - content: Text content or base64 encoded image
            - mime_type: MIME type (for images)

    Raises:
        FileProcessingError: If the file type is not supported or processing fails.
    """
    validate_filename(filename)
    logger.info("Processing uploaded file: %s (%d bytes)", filename, len(content))

    if not is_supported_file(filename):
        raise FileProcessingError(
            f"Unsupported file type for '{filename}'. "
            f"Supported types: text files, code files, and images."
        )

    validate_file_size(content, filename)

    # Validate content matches extension (security check)
    validate_file_content_type(content, filename)

    if is_text_file(filename):
        text_content = process_text_file(content, filename)
        return {
            "filename": filename,
            "type": "text",
            "content": text_content,
            "mime_type": "text/plain"
        }

    if is_image_file(filename):
        base64_content, mime_type = process_image_file(content, filename)
        return {
            "filename": filename,
            "type": "image",
            "content": base64_content,
            "mime_type": mime_type
        }

    # Should not reach here due to is_supported_file check
    raise FileProcessingError(f"Unknown file type for '{filename}'")


_UPLOADED_TAG_RE = re.compile(r"<(/?uploaded_(?:file|image)\b)", re.IGNORECASE)


def _neutralize_boundary_tags(content: str) -> str:
    """Escape <uploaded_file> and <uploaded_image> tags in untrusted content.

    Preserves all other XML, HTML, Markdown, and code content verbatim while
    preventing uploaded text from closing or forging prompt boundary wrappers.
    """
    return _UPLOADED_TAG_RE.sub(r"&lt;\1", content)


def format_file_context(processed_files: list) -> str:
    """
    Formats processed files into context string for the LLM.

    Uses XML-style tags as robust separators that won't conflict with
    markdown content containing triple backticks.

    Args:
        processed_files: List of processed file dictionaries.

    Returns:
        str: Formatted context string containing file contents.
    """
    if not processed_files:
        return ""

    context_parts = []

    for file_info in processed_files:
        filename = file_info.get("filename", "unknown")
        file_type = file_info.get("type", "unknown")
        content = file_info.get("content", "")

        if file_type == "text":
            # Use XML-style tags as robust separators to avoid conflicts
            # with markdown content that may contain triple backticks
            safe_content = _neutralize_boundary_tags(content)
            context_parts.append(
                f"<uploaded_file name=\"{filename}\">\n"
                f"{safe_content}\n"
                f"</uploaded_file>"
            )
        elif file_type == "image":
            # For images, we note their presence; actual image processing
            # would require vision-capable LLM
            context_parts.append(
                f"<uploaded_image name=\"{filename}\">\n"
                f"(Image content available for vision-capable models)\n"
                f"</uploaded_image>"
            )

    return "\n\n".join(context_parts)


def get_supported_extensions() -> dict:
    """
    Returns information about supported file extensions.

    Returns:
        dict: Dictionary with 'text' and 'image' keys containing lists of extensions.
    """
    return {
        "text": sorted(TEXT_EXTENSIONS),
        "image": sorted(IMAGE_EXTENSIONS),
        "max_text_size_mb": MAX_TEXT_FILE_SIZE / (1024 * 1024),
        "max_image_size_mb": MAX_IMAGE_FILE_SIZE / (1024 * 1024)
    }
