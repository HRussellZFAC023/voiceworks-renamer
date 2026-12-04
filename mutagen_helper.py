"""Write library tags through each format's native metadata representation."""

from base64 import b64encode
from pathlib import Path
import logging

from mutagen import File
from mutagen.flac import FLAC, Picture
from mutagen.id3 import (
    APIC, COMM, TALB, TCON, TCOP, TDRC, TENC, TIT2, TKEY, TPE1, TPE2, TPOS,
    TPUB, TRCK, TXXX, USLT, WOAS, ID3,
)
from mutagen.mp4 import MP4, MP4Cover, MP4FreeForm
from mutagen.oggopus import OggOpus
from mutagen.oggvorbis import OggVorbis
from PIL import Image

ID3_TEXT = {
    "title": TIT2, "album": TALB, "artist": TPE1, "albumartist": TPE2,
    "genre": TCON, "tracknumber": TRCK, "discnumber": TPOS, "date": TDRC,
    "copyright": TCOP, "encodedby": TENC, "publisher": TPUB, "key": TKEY,
}
MP4_TEXT = {
    "title": "©nam", "album": "©alb", "artist": "©ART", "albumartist": "aART",
    "genre": "©gen", "date": "©day", "comment": "©cmt", "lyrics": "©lyr",
    "description": "desc", "copyright": "cprt", "grouping": "©grp",
}
SUPPORTED = (FLAC, MP4, OggOpus, OggVorbis)


class MutagenHelper:
    """Update populated fields and preserve existing artwork and unrelated tags."""

    def __init__(self) -> None:
        self.logger = logging.getLogger(__name__)

    def update_metadata(
        self, file_path: str, tags: dict[str, str], track_number: int | None = None,
        work_folder: Path | None = None,
    ) -> bool:
        try:
            audio = File(file_path)
            if audio is None:
                return False
            if audio.tags is None:
                audio.add_tags()
            if not isinstance(audio.tags, ID3) and not isinstance(audio, SUPPORTED):
                return False

            values = {key: str(value) for key, value in tags.items()
                      if value is not None and str(value).strip()}
            if track_number is not None and "tracknumber" not in values:
                values["tracknumber"] = str(track_number)
            if "date" not in values and values.get("year"):
                values["date"] = values["year"]

            for key, value in values.items():
                if isinstance(audio.tags, ID3):
                    self._set_id3(audio.tags, key, value)
                elif isinstance(audio, MP4):
                    self._set_mp4(audio, key, value)
                else:
                    audio.tags[key] = [value]

            self._add_cover(audio, Path(file_path).parent, work_folder)
            audio.save()
            return True
        except Exception as error:
            self.logger.error("Could not update metadata for %s: %s", file_path, error)
            return False

    @staticmethod
    def _set_id3(tags: ID3, key: str, value: str) -> None:
        if key in ID3_TEXT:
            tags.add(ID3_TEXT[key](encoding=3, text=value))
        elif key == "comment":
            tags.add(COMM(encoding=3, lang="eng", desc="", text=value))
        elif key == "website":
            tags.add(WOAS(url=value))
        elif key == "lyrics":
            tags.add(USLT(encoding=3, lang="und", desc="", text=value))
        elif key.startswith("USLT::"):
            tags.add(USLT(encoding=3, lang=key.split("::", 1)[1], desc="", text=value))
        elif key != "year":
            tags.add(TXXX(encoding=3, desc=key, text=value))

    @staticmethod
    def _set_mp4(audio: MP4, key: str, value: str) -> None:
        if key in MP4_TEXT:
            audio[MP4_TEXT[key]] = [value]
        elif key in ("tracknumber", "discnumber"):
            number, _, count = value.partition("/")
            if number.isdecimal() and (not count or count.isdecimal()):
                atom = "trkn" if key == "tracknumber" else "disk"
                audio[atom] = [(int(number), int(count or "0"))]
        elif key != "year":
            audio[f"----:com.apple.iTunes:{key}"] = [MP4FreeForm(value.encode("utf-8"))]

    def _add_cover(self, audio, folder: Path, work_folder: Path | None) -> None:
        if isinstance(audio.tags, ID3):
            existing = audio.tags.getall("APIC")
        elif isinstance(audio, MP4):
            existing = audio.get("covr")
        elif isinstance(audio, FLAC):
            existing = audio.pictures
        else:
            existing = audio.tags.get("metadata_block_picture") or audio.tags.get("coverart")
        if existing:
            return

        cover = folder / "cover.jpg"
        if not cover.is_file() and work_folder is not None:
            cover = work_folder / "cover.jpg"
        if not cover.is_file():
            return

        try:
            with Image.open(cover) as image:
                image_format = image.format
                image.verify()
            if image_format not in ("JPEG", "PNG"):
                return
            data = cover.read_bytes()
        except (OSError, SyntaxError) as error:
            self.logger.warning("Could not read artwork %s: %s", cover, error)
            return

        mime = "image/jpeg" if image_format == "JPEG" else "image/png"
        if isinstance(audio.tags, ID3):
            audio.tags.add(APIC(encoding=3, mime=mime, type=3, desc="Cover", data=data))
        elif isinstance(audio, MP4):
            atom_format = MP4Cover.FORMAT_JPEG if image_format == "JPEG" else MP4Cover.FORMAT_PNG
            audio["covr"] = [MP4Cover(data, imageformat=atom_format)]
        else:
            picture = Picture()
            picture.type, picture.mime, picture.data = 3, mime, data
            if isinstance(audio, FLAC):
                audio.add_picture(picture)
            else:
                audio.tags["metadata_block_picture"] = [b64encode(picture.write()).decode("ascii")]
