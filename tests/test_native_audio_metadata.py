"""Round-trip the library fields using each supported audio container."""

import base64
import shutil
import subprocess

import pytest
from mutagen import File
from mutagen.flac import Picture
from PIL import Image
from mutagen_helper import MutagenHelper


@pytest.mark.parametrize(
    "extension,codec,title,albumartist,number,art",
    [
        ("mp3", "libmp3lame", "TIT2", "TPE2", "TRCK", "APIC:Cover"),
        ("wav", "pcm_s16le", "TIT2", "TPE2", "TRCK", "APIC:Cover"),
        ("m4a", "aac", "©nam", "aART", "trkn", "covr"),
        ("flac", "flac", "title", "albumartist", "tracknumber", None),
        ("opus", "libopus", "title", "albumartist", "tracknumber", "metadata_block_picture"),
        ("ogg", "vorbis", "title", "albumartist", "tracknumber", "metadata_block_picture"),
    ],
)
def test_native_tags_survive_reopen(
    tmp_path, extension, codec, title, albumartist, number, art
):
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is needed to generate the tiny audio fixture")
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    path = audio_dir / f"track.{extension}"
    subprocess.run(
        [
            ffmpeg, "-loglevel", "error", "-f", "lavfi", "-i",
            "sine=frequency=440:duration=0.1", "-c:a", codec, "-ac", "2", "-strict", "experimental", str(path),
        ],
        check=True,
    )
    cover = tmp_path / "cover.jpg"
    Image.new("RGB", (16, 16), color="red").save(cover)
    first_art = cover.read_bytes()

    writer = MutagenHelper()
    assert writer.update_metadata(
        str(path),
        {"title": "第一話", "album": "Japanese Album", "artist": "Narrator",
         "albumartist": "Publisher", "tracknumber": "3/10", "COMMENT_CUSTOM": "keep"},
        work_folder=tmp_path,
    )
    Image.new("RGB", (16, 16), color="blue").save(cover)
    assert writer.update_metadata(
        str(path),
        {"title": "第二話", "albumartist": "", "genre": "Voice Drama"},
        work_folder=tmp_path,
    )
    audio = File(path)
    if extension in ("mp3", "wav"):
        assert audio[title].text == ["第二話"]
        assert audio[albumartist].text == ["Publisher"]
        assert audio[number].text == ["3/10"]
        assert audio[art].data == first_art
        assert audio["TXXX:COMMENT_CUSTOM"].text == ["keep"]
        assert audio["TCON"].text == ["Voice Drama"]
    elif extension == "m4a":
        assert audio[title] == ["第二話"]
        assert audio[albumartist] == ["Publisher"]
        assert audio[number] == [(3, 10)]
        assert bytes(audio[art][0]) == first_art
        assert bytes(audio["----:com.apple.iTunes:COMMENT_CUSTOM"][0]) == b"keep"
        assert audio["©gen"] == ["Voice Drama"]
    else:
        assert audio[title] == ["第二話"]
        assert audio[albumartist] == ["Publisher"]
        assert audio[number] == ["3/10"]
        assert audio["COMMENT_CUSTOM"] == ["keep"]
        assert audio["genre"] == ["Voice Drama"]
        if art is None:
            assert audio.pictures[0].data == first_art
        else:
            assert Picture(base64.b64decode(audio[art][0])).data == first_art


def test_invalid_audio_is_left_untouched(tmp_path):
    corrupt = tmp_path / "corrupt.ogg"
    content = b"corrupt header bytes OggS unparseable data"
    corrupt.write_bytes(content)
    assert not MutagenHelper().update_metadata(str(corrupt), {"title": "New"})
    assert corrupt.read_bytes() == content
