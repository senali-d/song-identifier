from enum import Enum


class ErrorCode(Enum):
    """Every expected failure, with its HTTP status and the message the user sees."""

    NOTHING_TO_SEARCH = 400, "Paste a video link, or type some words you heard."
    INVALID_URL = 400, "Enter a full video link that starts with http:// or https://."
    UNSUPPORTED_SITE = 400, "This site is not supported. Try a link from another video site."
    NOT_SINGLE_VIDEO = 422, "This link is a playlist or channel. Paste the link to one video."
    LIVE_STREAM = 422, "Live streams are not supported. Try again when the recording is published."
    TOO_LONG = 422, "This video is longer than 1 hour. Try a shorter one."
    TOO_LARGE = 422, "This video's file is too large to process. Try a shorter one."
    VIDEO_UNAVAILABLE = (
        422,
        "This video could not be opened. It may be private, removed, restricted in some regions, "
        "or need a login.",
    )
    NO_AUDIO = 422, "This video has no readable audio."
    DOWNLOAD_FAILED = 502, "The video's audio could not be downloaded. Try again in a moment."
    NO_MATCH = 404, "No song was recognized in this video."
    WORDS_NOT_FOUND = (
        404,
        "No song was found for these words. Try more words, or a different line.",
    )
    LYRICS_FAILED = 502, "The lyrics service is busy. Try again in a minute."
    PROVIDER_LIMIT = (
        503,
        "The music recognition service refused the request because its API token is invalid or "
        "out of requests. The app's owner can set a new AUDD_API_TOKEN.",
    )
    PROVIDER_ERROR = 502, "The music recognition service had a problem. Try again in a moment."

    def __init__(self, status: int, message: str) -> None:
        self.status = status
        self.message = message


class IdentifyError(Exception):
    def __init__(self, code: ErrorCode) -> None:
        super().__init__(code.name)
        self.code = code
