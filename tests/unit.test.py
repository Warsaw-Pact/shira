import ast
import importlib
import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from click.testing import CliRunner


def _ensure_optional_deps():
	"""Stub optional runtime deps only when running in a minimal environment."""
	stubs = {
		"yt_dlp": {"YoutubeDL": MagicMock},
		"ytmusicapi": {"YTMusic": MagicMock},
		"mediafile": {
			"FileTypeError": type("FileTypeError", (Exception,), {}),
			"Image": MagicMock,
			"ImageType": MagicMock,
			"MediaFile": MagicMock,
		},
		"PIL": {"Image": MagicMock, "ImageFilter": MagicMock, "ImageOps": MagicMock},
		"requests_cache": {"CachedSession": MagicMock},
		"dateutil": {"parser": MagicMock()},
	}
	for mod_name, attrs in stubs.items():
		if mod_name in sys.modules:
			continue
		try:
			importlib.import_module(mod_name)
		except ImportError:
			mod = types.ModuleType(mod_name)
			for k, v in attrs.items():
				setattr(mod, k, v)
			sys.modules[mod_name] = mod


_ensure_optional_deps()

from shiradl import cli as cli_mod  # noqa: E402
from shiradl import dl as dl_mod  # noqa: E402
from shiradl import mbtag as mbtag_mod  # noqa: E402
from shiradl import metadata as metadata_mod  # noqa: E402
from shiradl import musicbrainz as mb_mod  # noqa: E402
from shiradl import tagging as tagging_mod  # noqa: E402
from shiradl import util as util_mod  # noqa: E402


def _make_dl(
	tmp_path: Path,
	*,
	final_path: Path | None = None,
	itag: str = "auto",
	truncate: int = 60,
	template_file: str = "{track:02d} {title}",
):
	return dl_mod.Dl(
		final_path=final_path if final_path is not None else tmp_path / "out",
		temp_path=tmp_path / "tmp",
		cookies_location=None,
		ffmpeg_location=Path("ffmpeg"),
		itag=itag,
		cover_size=1200,
		cover_format="jpg",
		cover_quality=94,
		template_folder="{albumartist}/{album}",
		template_file=template_file,
		exclude_tags=None,
		truncate=truncate,
		audio_preference="mp3",
	)


@pytest.mark.unit
def test_all_source_files_parse_on_python_311():
	for py_file in Path("shiradl").glob("*.py"):
		ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file), feature_version=(3, 11))


@pytest.mark.unit
def test_audio_preference_choice_and_no_download_excluded(tmp_path: Path):
	runner = CliRunner()
	res = runner.invoke(cli_mod.cli, ["--help"])
	assert res.exit_code == 0
	assert "opus|aac|mp3|m4a|ogg" in res.output

	bad = runner.invoke(cli_mod.cli, ["--audio-preference", "wav", "--no-config-file", "https://example.com"])
	assert bad.exit_code == 2

	cfg = tmp_path / "config.json"
	with patch.object(cli_mod.shutil, "which", return_value="/usr/bin/ffmpeg"):
		runner.invoke(cli_mod.cli, ["--config-location", str(cfg), "--help"])
	assert "no_download" in cli_mod.EXCLUDED_PARAMS

	cfg.write_text("{bad json", encoding="utf-8")
	res_cfg = runner.invoke(cli_mod.cli, ["--config-location", str(cfg), "https://example.com"])
	assert res_cfg.exit_code != 0
	assert "Failed to read config file" in res_cfg.output


@pytest.mark.unit
def test_final_inside_temp_aborts_and_normal_run_sets_temp_location(tmp_path: Path):
	runner = CliRunner()
	with patch.object(cli_mod.shutil, "which", return_value="/usr/bin/ffmpeg"):
		res_abort = runner.invoke(
			cli_mod.cli,
			["--no-config-file", "-f", str(tmp_path / "sub"), "-t", str(tmp_path), "https://example.com"],
			input="n\n",
		)
		assert res_abort.exit_code == 1
		assert "Caution: final path" in res_abort.output

		stub_calls = []

		class StubDl(dl_mod.Dl):
			def get_download_queue(self, url):
				self.soundcloud = False
				return [{"id": "vid1", "title": "Song", "url": url}]

			def get_ytmusic_watch_playlist(self, vid):
				return {"tracks": [{"videoId": vid}]}

			def get_tags(self, wp, track):
				return {
					"title": "Song",
					"artist": "Artist",
					"album": "Album",
					"albumartist": "Artist",
					"track": 1,
					"tracktotal": 1,
					"year": "2024",
					"date": "2024-01-01",
					"cover_url": "https://example.com/c.jpg",
				}

			def stub_download(self, temp_loc):
				stub_calls.append(temp_loc)

			def fixup(self, src, dst):
				dst.parent.mkdir(parents=True, exist_ok=True)
				dst.write_bytes(b"audio")

		preexisting = tmp_path / "tmp_existing"
		preexisting.mkdir()
		keep_file = preexisting / "keep.txt"
		keep_file.write_text("do not delete", encoding="utf-8")

		with (
			patch.object(cli_mod, "Dl", StubDl),
			patch.object(cli_mod, "musicbrainz_enrich_tags", side_effect=lambda tags, *a, **kw: tags),
			patch.object(cli_mod, "metadata_applier"),
		):
			res_ok = runner.invoke(
				cli_mod.cli,
				[
					"--no-config-file",
					"--no-download",
					"-f",
					str(tmp_path / "out"),
					"-t",
					str(preexisting),
					"https://music.youtube.com/watch?v=vid1",
				],
			)
		assert res_ok.exit_code == 0, res_ok.output
		assert stub_calls == [preexisting / "vid1.m4a"]
		assert keep_file.exists()


@pytest.mark.unit
def test_dl_formats_lyrics_state_reset_and_fixup(tmp_path: Path):
	captured = []

	class FakeYDL:
		def __init__(self, opts):
			captured.append((opts, []))

		def __enter__(self):
			return self

		def __exit__(self, *args):
			return False

		def download(self, url):
			captured[-1][1].append(url)

	d = _make_dl(tmp_path, itag="auto")
	with (
		patch.object(dl_mod, "YoutubeDL", FakeYDL),
		patch.object(dl_mod.shutil, "which", return_value="/usr/bin/ffmpeg"),
	):
		d.download("abc123", tmp_path / "a.m4a")
		d.download_souncloud("https://soundcloud.com/a/b", tmp_path / "b.mp3")

	assert captured[0][0]["format"] == "141/140/bestaudio[ext=m4a]/bestaudio"
	assert captured[0][1] == ["https://music.youtube.com/watch?v=abc123"]
	assert captured[1][0]["format"] == "bestaudio[ext=mp3]/bestaudio/best"
	assert captured[1][0]["outtmpl"] == str(tmp_path / "b.%(ext)s")
	assert captured[1][0]["postprocessors"] == [
		{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "0"}
	]
	assert captured[1][0]["ffmpeg_location"] == "/usr/bin/ffmpeg"
	assert "audio_preference" not in captured[1][0]

	# Explicit itag is honored
	d_explicit = _make_dl(tmp_path, itag="140")
	with patch.object(dl_mod, "YoutubeDL", FakeYDL):
		d_explicit.download("abc123", tmp_path / "c.m4a")
	assert captured[2][0]["format"] == "140"

	# truncate == 4 does not yield empty filename
	d_trunc = _make_dl(tmp_path, truncate=4)
	assert d_trunc.truncate is None

	# get_download_queue resets soundcloud and final_path between URLs
	infos = {
		"https://soundcloud.com/a/b": {"webpage_url": "https://soundcloud.com/a/b", "webpage_url_basename": "b"},
		"https://music.youtube.com/watch?v=x": {"webpage_url": "https://music.youtube.com/watch?v=x", "webpage_url_basename": "watch"},
	}
	d_multi = _make_dl(tmp_path, final_path=Path("./YouTube Music"))
	with patch.object(d_multi, "get_ydl_extract_info", side_effect=lambda u: infos[u]):
		d_multi.get_download_queue("https://soundcloud.com/a/b")
		assert d_multi.soundcloud is True
		assert d_multi.final_path == Path("./SoundCloud")
		d_multi.get_download_queue("https://music.youtube.com/watch?v=x")
		assert d_multi.soundcloud is False
		assert d_multi.final_path == Path("./YouTube Music")

	# Lyrics are fetched even for track 1
	d_tags = _make_dl(tmp_path)
	d_tags.ytmusic = MagicMock()
	d_tags.ytmusic.get_album.return_value = {
		"title": "Album",
		"artists": [{"name": "Artist"}],
		"trackCount": 2,
		"year": "2024",
		"audioPlaylistId": "PL1",
	}
	d_tags.ytmusic.get_lyrics.return_value = {"lyrics": "la la la"}
	wp = {
		"tracks": [
			{
				"videoId": "v1",
				"title": "Track 1",
				"artists": [{"name": "Artist"}],
				"album": {"id": "MPRE1"},
				"thumbnail": [{"url": "https://img/a=w60"}],
			}
		],
		"lyrics": "lyr-id",
	}
	with patch.object(d_tags, "get_ydl_extract_info", return_value={"entries": [{"id": "v1"}, {"id": "v2"}]}):
		tags = d_tags.get_tags(wp, {"release_date": "20240102"})
	assert tags["track"] == 1
	assert tags["lyrics"] == "la la la"

	# fixup skips -movflags +faststart for mp3 and passes -y
	cmds = []
	with (
		patch.object(d, "get_audio_codec", return_value="mp3"),
		patch.object(dl_mod.subprocess, "run", side_effect=lambda cmd, **kw: cmds.append(cmd)),
	):
		d.fixup(tmp_path / "b.mp3", tmp_path / "b_fixed.mp3")
	assert "-y" in cmds[0]
	assert "-movflags" not in cmds[0]

	# save_cover prefers cover_bytes over cover_url
	cover_out = tmp_path / "Cover.jpg"
	with patch.object(dl_mod, "get_cover") as mock_get_cover:
		d.save_cover({"cover_bytes": b"local-bytes", "cover_url": "https://example.com/c.jpg"}, cover_out)
	assert cover_out.read_bytes() == b"local-bytes"
	mock_get_cover.assert_not_called()


@pytest.mark.unit
def test_metadata_helpers():
	# smart_tag does not mutate additional_values and handles empty input
	extra = ["A"]
	val, _ = metadata_mod.smart_tag(["k"], {"k": "B"}, extra)
	assert extra == ["A"]
	assert val in {"A", "B"}
	assert metadata_mod.smart_tag(["missing"], {}, []) == ("", [])

	# get_year raises descriptive ValueError when missing
	with pytest.raises(ValueError, match="missing"):
		metadata_mod.get_year({})
	with pytest.raises(ValueError, match="missing"):
		metadata_mod.get_year({}, {})

	# dash_split picks non-keyword side for remix titles
	obj = {"artist": [], "title": []}
	res = metadata_mod.dash_split({"title": "DJ Remix - Real Song", "channel": "DJ"}, "title", obj)
	assert res["title"] == ["Real Song"]
	assert res["artist"] == ["DJ"]

	# clean_title drops whitespace-only brackets and avoids collapsing duplicates wrongly
	assert metadata_mod.clean_title("Song [   ] [Live]") == "Song"
	assert metadata_mod.clean_title("IDOL【ENGLISH EDM COVER】「アイドル」") == "IDOL [ENGLISH EDM COVER] [アイドル]"

	# get_youtube_maxres_thumbnail uses passed url and skips non-ok responses
	class FakeRes:
		def __init__(self, ok):
			self.ok = ok

	mock_req = MagicMock()
	mock_req.get.side_effect = [FakeRes(False), FakeRes(True)]
	with patch.object(metadata_mod, "req", mock_req):
		thumb = metadata_mod.get_youtube_maxres_thumbnail(
			{
				"thumbnail": "https://fallback",
				"thumbnails": [
					{"url": "https://img/hqdefault.jpg"},
					{"url": "https://img/maxresdefault.jpg"},
				],
			}
		)
	assert thumb == "https://img/hqdefault.jpg"


@pytest.mark.unit
def test_musicbrainz_helpers_and_state_isolation():
	# Missing joinphrase defaults to "&", not literal "None"
	acreds = [
		{"name": "A", "sort-name": "A", "artist": {"id": "1", "name": "A", "sort-name": "A"}},
		{"name": "B", "sort-name": "B", "artist": {"id": "2", "name": "B", "sort-name": "B"}},
	]
	assert mb_mod.check_artist_match("A & B", acreds) is True
	assert mb_mod.check_artist_match("None", []) is False

	# save_song_dict does not mix artist from track 1 with album from track 2
	song = mb_mod.MBSong(title="Target Song", artist="Real Artist", album="Real Album")
	tracks = [
		{
			"id": "r1",
			"title": "Different Song",
			"artist-credit": [{"name": "Real Artist", "sort-name": "Real Artist", "artist": {"id": "a1", "name": "Real Artist", "sort-name": "Real Artist"}}],
			"releases": [{"id": "rel1", "title": "Other Album", "artist-credit": [], "release-group": {"id": "rg1"}, "date": "2020"}],
		},
		{
			"id": "r2",
			"title": "Another Song",
			"artist-credit": [{"name": "Wrong Artist", "sort-name": "Wrong Artist", "artist": {"id": "a2", "name": "Wrong Artist", "sort-name": "Wrong Artist"}}],
			"releases": [{"id": "rel2", "title": "Real Album", "artist-credit": [], "release-group": {"id": "rg2"}, "date": "2020"}],
		},
	]
	with patch.object(song, "fetch_artist") as mock_fetch_artist:
		song.save_song_dict(tracks)
	assert song.song_dict is None
	assert song.mb_artistid == "a1"
	assert song.mb_releasegroupid is None
	mock_fetch_artist.assert_not_called()

	# Lucene escaping handles quotes and backslashes
	assert mb_mod._escape_lucene_quoted('A "B" \\ C') == 'A \\"B\\" \\\\ C'

	# musicbrainz_enrich_tags handles errors without crashing
	tags = {"title": "T", "artist": "A", "album": "Al", "albumartist": "A", "track": 1, "tracktotal": 1, "year": "2020", "date": "2020-01-01", "cover_url": ""}
	with patch.object(mb_mod.MBSong, "fetch_song", side_effect=RuntimeError("offline")):
		assert mb_mod.musicbrainz_enrich_tags(tags) is tags


@pytest.mark.unit
def test_musicbrainz_get_with_retry():
	class FakeResp:
		def __init__(self, status_code: int, text: str = "{}", headers: dict | None = None):
			self.status_code = status_code
			self.text = text
			self.headers = headers or {}
			self.url = "https://musicbrainz.org/ws/2/test"

	song = mb_mod.MBSong(title="Target", artist="Artist", album="Album")

	# Immediate 200: no sleep
	song.req = MagicMock()
	song.req.get.return_value = FakeResp(200)
	with patch.object(mb_mod.time, "sleep") as mock_sleep:
		res = song._get_with_retry("https://musicbrainz.org/ws/2/recording", params={"fmt": "json"})
	assert res.status_code == 200
	mock_sleep.assert_not_called()
	song.req.get.assert_called_once_with(
		"https://musicbrainz.org/ws/2/recording", params={"fmt": "json"}, headers=song.head
	)

	# 503 with Retry-After, then 503 with invalid header, then 200
	song.req = MagicMock()
	song.req.get.side_effect = [
		FakeResp(503, headers={"Retry-After": "1"}),
		FakeResp(503, headers={"Retry-After": "not-a-number"}),
		FakeResp(200),
	]
	with patch.object(mb_mod.time, "sleep") as mock_sleep:
		res = song._get_with_retry("https://musicbrainz.org/ws/2/recording")
	assert res.status_code == 200
	assert [c.args[0] for c in mock_sleep.call_args_list] == [1.5, 2.0]

	# Exhausted retries: returns 503 after max_retries retries without sleeping on last attempt
	song.req = MagicMock()
	song.req.get.return_value = FakeResp(503, headers={"Retry-After": "999"})
	with patch.object(mb_mod.time, "sleep") as mock_sleep:
		res = song._get_with_retry("https://musicbrainz.org/ws/2/artist", max_retries=4)
	assert res.status_code == 503
	assert song.req.get.call_count == 5
	assert [c.args[0] for c in mock_sleep.call_args_list] == [10.5, 11.0, 11.5, 12.0]

	# fetch_song and fetch_artist route through _get_with_retry
	song.req = MagicMock()
	song.req.get.side_effect = [
		FakeResp(503, headers={"Retry-After": "1"}),
		FakeResp(200, text='{"recordings": []}'),
		FakeResp(503, headers={"Retry-After": "1"}),
		FakeResp(200, text='{"artists": []}'),
	]
	with patch.object(mb_mod.time, "sleep") as mock_sleep:
		song.fetch_song()
	assert song.req.get.call_count == 4
	assert mock_sleep.call_count == 2


@pytest.mark.unit
def test_mbtag_and_tagging_and_util_helpers(tmp_path: Path):
	# mbtag supports m4a and does not save on error or empty MBIDs
	assert mbtag_mod.is_supported_song_file("track.m4a") is True

	fake_handle = MagicMock()
	fake_handle.title = "Song"
	fake_handle.artist = "Artist"
	fake_handle.album = "Album"
	fake_handle.as_dict.return_value = {"mb_releasetrackid": "keep"}

	with (
		patch.object(mbtag_mod, "MediaFile", return_value=fake_handle),
		patch.object(mbtag_mod.MBSong, "fetch_song", side_effect=RuntimeError("fail")),
	):
		mbtag_mod.process_song("track.m4a", 0, 1, False, True)
	fake_handle.save.assert_not_called()

	# SoundCloud local cover strips trailing slash and query string
	img = tmp_path / "my-track.jpg"
	img.write_bytes(b"img-data")
	assert tagging_mod.get_cover_local(tmp_path, "https://soundcloud.com/user/my-track/?si=123", True) == b"img-data"

	# progprint handles total == 0 without ZeroDivisionError
	util_mod.progprint(0, 0, message="done", end="\n")

	# test_config.json parses and matches current CLI keys
	cfg = json.loads(Path("tests/test_config.json").read_text(encoding="utf-8"))
	assert {"cover_img", "cover_crop", "audio_preference", "no_download"}.issubset(cfg.keys())


@pytest.mark.unit
def test_final_audit_edge_cases(tmp_path: Path):
	# 1. SoundCloud set playlist is expanded without double-appending the playlist dict
	d = _make_dl(tmp_path, final_path=Path("./YouTube Music"))
	sc_set = {
		"_type": "playlist",
		"webpage_url": "https://soundcloud.com/user/sets/my-playlist",
		"webpage_url_basename": "my-playlist",
		"entries": [{"id": "1", "title": "One", "url": "https://soundcloud.com/user/one"}, None],
	}
	with patch.object(d, "get_ydl_extract_info", return_value=sc_set):
		queue = d.get_download_queue("https://soundcloud.com/user/sets/my-playlist")
	assert d.soundcloud is True
	assert len(queue) == 1 and queue[0]["id"] == "1"

	# 2. get_ytmusic_watch_playlist guards empty tracks list
	d.soundcloud = False
	d.ytmusic = MagicMock()
	d.ytmusic.get_watch_playlist.return_value = {"tracks": []}
	with pytest.raises(Exception, match="not available"):
		d.get_ytmusic_watch_playlist("missing")

	# 3. get_sanizated_string strips whitespace before trailing-dot replacement
	assert d.get_sanizated_string("Album. ", True) == "Album_"

	# 4. get_final_location decodes single bytes tag values
	d_tpl = _make_dl(tmp_path, template_file="{mb_releasetrackid}")
	assert d_tpl.get_final_location({"albumartist": "A", "album": "Al", "mb_releasetrackid": b"mbid-123"}).name == "mbid-123.m4a"

	# 5. __collect_tags handles missing audioPlaylistId cleanly
	d.ytmusic.get_album.return_value = {"title": "Al", "artists": [{"name": "A"}], "trackCount": 1, "year": "2024"}
	wp = {
		"tracks": [{"videoId": "v1", "title": "T", "artists": [{"name": "A"}], "album": {"id": "MPRE1"}, "thumbnail": [{"url": "https://img/a=w60"}]}],
		"lyrics": None,
	}
	assert d.get_tags(wp, {"release_date": "20240101"})["track"] == 1

	# 6. smart_metadata skips get_1x1_cover on empty thumbnail and handles album=None
	with patch.object(metadata_mod, "get_1x1_cover") as mock_cover:
		md = metadata_mod.smart_metadata(
			{"title": "Track", "channel": "Chan", "album": None, "upload_date": "20240101", "thumbnails": [], "thumbnail": ""},
			tmp_path,
		)
	mock_cover.assert_not_called()
	assert md["album"] == "Track (Single)"
	assert "cover_bytes" not in md

	# 7. get_date_str skips empty string first-release-date and falls back to release date
	song = mb_mod.MBSong(title="T", artist="A", album="Al")
	song.song_dict = {  # type: ignore[assignment]
		"id": "r1",
		"title": "T",
		"artist-credit": [],
		"first-release-date": "",
		"releases": [
			{"id": "rel1", "title": "Al", "artist-credit": [], "release-group": {"id": "rg1"}, "date": ""},
			{"id": "rel2", "title": "Al", "artist-credit": [], "release-group": {"id": "rg1"}, "date": "2022-05"},
		],
	}
	assert song.get_date_str() == "2022-05-01"

	# 8. musicbrainz_enrich_tags joins list artist names with " & "
	captured_artists: list[str] = []

	def fake_init(self, title="", artist="", album="", **kw):
		captured_artists.append(artist)
		self.song_dict = None
		self.song_detail = None
		self.artist_dict = None
		self.album_dict = None
		self.mb_releasetrackid = None
		self.mb_releasegroupid = None
		self.mb_artistid = None

	tags = {
		"title": "T",
		"artist": ["A1", "A2"],
		"album": "Al",
		"albumartist": "A1",
		"track": 1,
		"tracktotal": 1,
		"year": "2020",
		"date": "2020-01-01",
		"cover_url": "",
	}
	with (
		patch.object(mb_mod.MBSong, "__init__", fake_init),
		patch.object(mb_mod.MBSong, "fetch_song"),
	):
		mb_mod.musicbrainz_enrich_tags(tags)  # type: ignore[arg-type]
	assert captured_artists == ["A1 & A2"]

	# 9. --url-txt ignores blank lines and comments; SoundCloud flat set entries use track['url'] and cover_img doesn't KeyError
	links_file = tmp_path / "links.txt"
	links_file.write_text("\n# comment\n  https://soundcloud.com/user/sets/s1  \n\n", encoding="utf-8")
	seen_queue_urls: list[str] = []
	sc_downloads: list[str] = []
	cover_file = tmp_path / "cover.jpg"
	cover_file.write_bytes(b"jpg")

	class StubSCDl(dl_mod.Dl):
		def get_download_queue(self, url):
			seen_queue_urls.append(url)
			self.soundcloud = True
			return [{"id": "sc1", "title": "SC Track", "url": "https://soundcloud.com/user/sc-track"}]

		def get_ytmusic_watch_playlist(self, vid):
			return None

		def get_ydl_extract_info(self, url):
			return {
				"id": "sc1",
				"title": "SC Track",
				"uploader": "user",
				"webpage_url_domain": "soundcloud.com",
				"upload_date": "20240101",
				"thumbnails": [],
				"thumbnail": "",
			}

		def download_souncloud(self, url, temp_loc):
			sc_downloads.append(url)

		def fixup(self, src, dst):
			dst.parent.mkdir(parents=True, exist_ok=True)
			dst.write_bytes(b"mp3")

	runner = CliRunner()
	with (
		patch.object(cli_mod.shutil, "which", return_value="/usr/bin/ffmpeg"),
		patch.object(cli_mod, "Dl", StubSCDl),
		patch.object(cli_mod, "musicbrainz_enrich_tags", side_effect=lambda t, *a, **kw: t),
		patch.object(cli_mod, "metadata_applier"),
	):
		res = runner.invoke(
			cli_mod.cli,
			[
				"--no-config-file",
				"--url-txt",
				"--cover-img",
				str(cover_file),
				"-f",
				str(tmp_path / "out"),
				"-t",
				str(tmp_path / "tmp"),
				str(links_file),
			],
		)
	assert res.exit_code == 0, res.output
	assert seen_queue_urls == ["https://soundcloud.com/user/sets/s1"]
	assert sc_downloads == ["https://soundcloud.com/user/sc-track"]


@pytest.mark.unit
def test_wmp_tags_and_interactive_mb_retry(tmp_path: Path, caplog):
	# 1. MusicBrainz extractors: genres (plus tags fallback), composers (recording + work rels), copyright
	song = mb_mod.MBSong(title="T", artist="A", album="Al")
	song.song_detail = {
		"genres": [
			{"name": "synthwave", "count": 2},
			{"name": "electronic", "count": 5},
			{"name": "Electronic", "count": 1},
			{"name": "retrowave", "count": 3},
			{"name": "pop", "count": 1},
		],
		"relations": [
			{"type": "composer", "artist": {"name": "Composer One"}},
			{
				"type": "performance",
				"work": {
					"relations": [
						{"type": "composer", "artist": {"name": "Composer Two"}},
						{"type": "composer", "artist": {"name": "composer one"}},
						{"type": "lyricist", "artist": {"name": "Not Composer"}},
					]
				},
			},
		],
		"copyright": "© 2025 Example Label",
	}
	assert song.extract_genres() == ["Electronic", "Retrowave", "Synthwave"]
	assert song.extract_composers() == ["Composer One", "Composer Two"]
	assert song.extract_copyright() == "© 2025 Example Label"

	# Fallback to positively voted tags when genres is empty; empty composer/copyright stay absent
	song.song_detail = {
		"genres": [],
		"tags": [
			{"name": "bad tag", "count": -1},
			{"name": "indie rock", "count": 4},
			{"name": "dream pop", "count": 2},
		],
		"relations": [],
	}
	assert song.extract_genres() == ["Indie Rock", "Dream Pop"]
	assert song.extract_composers() == []
	assert song.extract_copyright() is None

	# 2. musicbrainz_enrich_tags records error in failed_reason_out on detail failure while keeping MBIDs
	class FakeResp:
		def __init__(self, status_code: int, text: str = "{}"):
			self.status_code = status_code
			self.text = text
			self.headers: dict[str, str] = {}
			self.url = "https://musicbrainz.org/ws/2/test"

	rec_payload = json.dumps(
		{
			"recordings": [
				{
					"id": "rec-1",
					"title": "Song",
					"artist-credit": [{"name": "Artist", "sort-name": "Artist", "artist": {"id": "a-1", "name": "Artist", "sort-name": "Artist"}}],
					"releases": [{"id": "rel-1", "title": "Album", "artist-credit": [], "release-group": {"id": "rg-1"}, "date": "2024"}],
				}
			]
		}
	)
	base_tags = {
		"title": "Song",
		"artist": "Artist",
		"album": "Album",
		"albumartist": "Artist",
		"track": 1,
		"tracktotal": 1,
		"year": "2024",
		"date": "2024-01-01",
		"cover_url": "",
	}
	mb_errs: list[str] = []
	with (
		patch.object(mb_mod.MBSong, "_get_with_retry", side_effect=[FakeResp(200, rec_payload), FakeResp(503)]),
	):
		enriched = mb_mod.musicbrainz_enrich_tags(dict(base_tags), skip_encode=True, failed_reason_out=mb_errs)  # type: ignore[arg-type]
	assert enriched["mb_releasetrackid"] == "rec-1"
	assert len(mb_errs) == 1 and "503" in mb_errs[0]

	# Excluded genre, composer, copyright skips detail lookup
	mb_errs_skip: list[str] = []
	with patch.object(mb_mod.MBSong, "_get_with_retry", return_value=FakeResp(200, rec_payload)) as mock_get:
		mb_mod.musicbrainz_enrich_tags(
			dict(base_tags),  # type: ignore[arg-type]
			skip_encode=True,
			exclude_tags=["genre", "composer", "copyright"],
			failed_reason_out=mb_errs_skip,
		)
	assert mock_get.call_count == 1
	assert mb_errs_skip == []

	# 3. smart_metadata preserves real yt-dlp copyright and omits blank/missing copyright
	with patch.object(metadata_mod, "get_1x1_cover"):
		md_c = metadata_mod.smart_metadata(
			{"title": "T", "channel": "C", "upload_date": "20240101", "copyright": " 2024 Artist ", "thumbnail": ""},
			tmp_path,
		)
		md_no_c = metadata_mod.smart_metadata(
			{"title": "T", "channel": "C", "upload_date": "20240101", "copyright": "   ", "thumbnail": ""},
			tmp_path,
		)
	assert md_c["copyright"] == "2024 Artist"
	assert "copyright" not in md_no_c

	# 4. metadata_applier writes genre, composer, copyright (and respects exclude_tags)
	class FakeMF:
		writes: dict[str, object]
		deleted: bool
		saved: bool

		def __init__(self):
			object.__setattr__(self, "writes", {})
			object.__setattr__(self, "deleted", False)
			object.__setattr__(self, "saved", False)

		def delete(self):
			object.__setattr__(self, "deleted", True)

		def save(self):
			object.__setattr__(self, "saved", True)

		def __setattr__(self, name, value):
			self.writes[name] = value

	test_tags = {
		**base_tags,
		"genre": ["Electronic", "Synthwave"],
		"composer": ["C1", "C2"],
		"copyright": "© 2025 Label",
	}
	h1 = FakeMF()
	with patch.object(tagging_mod, "MediaFile", return_value=h1):
		tagging_mod.metadata_applier(test_tags, tmp_path / "a.m4a", ["cover"], fallback_mv=True)  # type: ignore[arg-type]
	assert h1.deleted and h1.saved
	assert h1.writes["genre"] == "Electronic; Synthwave"
	assert h1.writes["composer"] == "C1; C2"
	assert h1.writes["copyright"] == "© 2025 Label"

	h2 = FakeMF()
	with patch.object(tagging_mod, "MediaFile", return_value=h2):
		tagging_mod.metadata_applier(test_tags, tmp_path / "b.m4a", ["cover", "genres", "composer", "copyright"], fallback_mv=False)  # type: ignore[arg-type]
	assert not ({"genre", "genres", "composer", "copyright"} & set(h2.writes.keys()))

	h3 = FakeMF()
	with patch.object(tagging_mod, "MediaFile", return_value=h3):
		tagging_mod.metadata_applier(test_tags, tmp_path / "c.m4a", ["cover"], fallback_mv=False)  # type: ignore[arg-type]
	assert h3.writes["genres"] == ["Electronic", "Synthwave"]

	# 5. CLI reports non-critical error count and interactively retries MB tagging without re-downloading
	stub_calls: list[Path] = []
	applied_calls: list[tuple[dict, Path]] = []

	class RetryStubDl(dl_mod.Dl):
		def get_download_queue(self, url):
			self.soundcloud = False
			return [{"id": "vid_retry", "title": "Retry Track", "url": url}]

		def get_ytmusic_watch_playlist(self, vid):
			return {"tracks": [{"videoId": vid}]}

		def get_tags(self, wp, track):
			return dict(base_tags)  # type: ignore[return-value]

		def stub_download(self, temp_loc):
			stub_calls.append(temp_loc)

		def fixup(self, src, dst):
			dst.parent.mkdir(parents=True, exist_ok=True)
			dst.write_bytes(b"audio")

	call_idx = 0

	def fake_enrich(tags, skip_encode=False, exclude_tags=None, use_mbid_data=True, failed_reason_out=None):
		nonlocal call_idx
		call_idx += 1
		if call_idx == 1:
			if failed_reason_out is not None:
				failed_reason_out.append("fetch_song: status code 503")
			return tags
		tags["genre"] = ["Synthwave"]
		tags["composer"] = ["Composer One"]
		return tags

	def fake_applier(tags, path, exclude_tags):
		applied_calls.append((dict(tags), path))

	fake_stdin = MagicMock()
	fake_stdin.isatty.return_value = True
	runner = CliRunner()
	with (
		patch.object(cli_mod.shutil, "which", return_value="/usr/bin/ffmpeg"),
		patch.object(cli_mod, "Dl", RetryStubDl),
		patch.object(cli_mod, "musicbrainz_enrich_tags", side_effect=fake_enrich),
		patch.object(cli_mod, "metadata_applier", side_effect=fake_applier),
		patch.object(cli_mod.click, "get_text_stream", return_value=fake_stdin),
		patch.object(cli_mod.click, "confirm", return_value=True) as mock_confirm,
	):
		res = runner.invoke(
			cli_mod.cli,
			[
				"--no-config-file",
				"--no-download",
				"-f",
				str(tmp_path / "out"),
				"-t",
				str(tmp_path / "tmp"),
				"https://music.youtube.com/watch?v=vid_retry",
			],
		)
	assert res.exit_code == 0, res.output
	assert "Done (0 error(s), 1 non-critical error(s))" in caplog.text
	assert "MusicBrainz retry finished (1/1 updated)" in caplog.text
	mock_confirm.assert_called_once()
	assert len(stub_calls) == 1  # audio was NOT re-downloaded
	assert len(applied_calls) == 2
	assert applied_calls[1][0]["genre"] == ["Synthwave"]
	assert applied_calls[1][0]["composer"] == ["Composer One"]
	assert applied_calls[1][1].exists()


@pytest.mark.unit
def test_interactive_mb_retry_loop(tmp_path: Path, caplog):
	def _run_case(out_name: str, confirm_answers: list[bool]):
		stub_calls: list[Path] = []
		enrich_history: list[str] = []
		applied_calls: list[tuple[dict, Path]] = []
		attempts: dict[str, int] = {"Track A": 0, "Track B": 0}

		class MultiRetryStubDl(dl_mod.Dl):
			def get_download_queue(self, url):
				self.soundcloud = False
				return [
					{"id": "vid_a", "title": "Track A", "url": url},
					{"id": "vid_b", "title": "Track B", "url": url},
				]

			def get_ytmusic_watch_playlist(self, vid):
				return {"tracks": [{"videoId": vid}]}

			def get_tags(self, wp, track):
				title = "Track A" if wp["tracks"][0]["videoId"] == "vid_a" else "Track B"
				return {
					"title": title,
					"artist": "Artist",
					"album": "Album",
					"albumartist": "Artist",
					"track": 1 if title == "Track A" else 2,
					"tracktotal": 2,
					"year": "2024",
					"date": "2024-01-01",
					"cover_url": "",
				}

			def stub_download(self, temp_loc):
				stub_calls.append(temp_loc)

			def fixup(self, src, dst):
				dst.parent.mkdir(parents=True, exist_ok=True)
				dst.write_bytes(b"audio")

		def fake_enrich(tags, skip_encode=False, exclude_tags=None, use_mbid_data=True, failed_reason_out=None):
			title = str(tags["title"])
			enrich_history.append(title)
			attempts[title] += 1
			# Initial run fails both; retry round 1 recovers Track A only; retry round 2 recovers Track B.
			if attempts[title] == 1 or (title == "Track B" and attempts[title] == 2):
				if failed_reason_out is not None:
					failed_reason_out.append("fetch_song: status code 503")
				return tags
			tags["genre"] = ["Synthwave"]
			return tags

		def fake_applier(tags, path, exclude_tags):
			applied_calls.append((dict(tags), path))

		fake_stdin = MagicMock()
		fake_stdin.isatty.return_value = True
		runner = CliRunner()
		caplog.clear()
		with (
			patch.object(cli_mod.shutil, "which", return_value="/usr/bin/ffmpeg"),
			patch.object(cli_mod, "Dl", MultiRetryStubDl),
			patch.object(cli_mod, "musicbrainz_enrich_tags", side_effect=fake_enrich),
			patch.object(cli_mod, "metadata_applier", side_effect=fake_applier),
			patch.object(cli_mod.click, "get_text_stream", return_value=fake_stdin),
			patch.object(cli_mod.click, "confirm", side_effect=confirm_answers) as mock_confirm,
		):
			res = runner.invoke(
				cli_mod.cli,
				[
					"--no-config-file",
					"--no-download",
					"-f",
					str(tmp_path / out_name),
					"-t",
					str(tmp_path / f"{out_name}_tmp"),
					"https://music.youtube.com/playlist?list=PLtest",
				],
			)
		prompts = [c.args[0] for c in mock_confirm.call_args_list]
		return res, caplog.text, prompts, stub_calls, enrich_history, applied_calls

	# Case 1: retry rounds continue until every remaining failed track succeeds
	res1, log1, prompts1, stubs1, history1, applied1 = _run_case("all_recover", [True, True])
	assert res1.exit_code == 0, res1.output
	assert "Done (0 error(s), 2 non-critical error(s))" in log1
	assert "MusicBrainz retry finished (1/2 updated)" in log1
	assert "MusicBrainz retry finished (1/1 updated)" in log1
	assert prompts1 == [
		"Do you want to retry fetching MusicBrainz tags for 2 failed track(s)?",
		"Do you want to retry fetching MusicBrainz tags for 1 failed track(s)?",
	]
	assert history1 == ["Track A", "Track B", "Track A", "Track B", "Track B"]
	assert len(stubs1) == 2
	assert len(applied1) == 4
	assert applied1[2][0]["title"] == "Track A" and applied1[2][0]["genre"] == ["Synthwave"]
	assert applied1[3][0]["title"] == "Track B" and applied1[3][0]["genre"] == ["Synthwave"]

	# Case 2: user answers 'n' after partial recovery -> loop stops immediately
	res2, log2, prompts2, stubs2, history2, applied2 = _run_case("stop_on_no", [True, False])
	assert res2.exit_code == 0, res2.output
	assert "Done (0 error(s), 2 non-critical error(s))" in log2
	assert "MusicBrainz retry finished (1/2 updated)" in log2
	assert "MusicBrainz retry finished (1/1 updated)" not in log2
	assert prompts2 == [
		"Do you want to retry fetching MusicBrainz tags for 2 failed track(s)?",
		"Do you want to retry fetching MusicBrainz tags for 1 failed track(s)?",
	]
	assert history2 == ["Track A", "Track B", "Track A", "Track B"]
	assert len(stubs2) == 2
	assert len(applied2) == 3


@pytest.mark.unit
def test_get_final_location_skips_binary_tags(tmp_path: Path):
	d = _make_dl(tmp_path, template_file="{mb_releasetrackid}")
	d.template_folder = "{artist}"
	final = d.get_final_location(
		{
			"artist": ["Artist1", b"Artist2", b"\xff\xd8"],
			"album": "Album",
			"mb_releasetrackid": b"mbid-123",
			"cover_bytes": b"\xff\xd8\xff\xe0\x00\x10JFIF",
			"cover": b"\x89PNG\r\n\x1a\n",
			"raw_blob": b"\xff\xfe\x00",
		},
		extension=".mp3",
	)
	assert final == d.final_path / "Artist1 & Artist2" / "mbid-123.mp3"


@pytest.mark.unit
def test_audit_round_2_bugfixes(tmp_path: Path, capsys):
	# 1. metadata_applier skips empty date and missing/empty cover_url without calling get_cover
	class FakeMF:
		writes: dict[str, object]
		saved: bool

		def __init__(self):
			object.__setattr__(self, "writes", {})
			object.__setattr__(self, "saved", False)

		def delete(self):
			pass

		def save(self):
			object.__setattr__(self, "saved", True)

		def __setattr__(self, name, value):
			self.writes[name] = value

	mf = FakeMF()
	with (
		patch.object(tagging_mod, "MediaFile", return_value=mf),
		patch.object(tagging_mod, "get_cover") as mock_get_cover,
	):
		tagging_mod.metadata_applier(
			{"title": "T", "album": "Al", "artist": "A", "albumartist": "A", "track": 1, "tracktotal": 1, "year": "2024", "date": "", "cover_url": ""},
			tmp_path / "no_cover.mp3",
			[],
		)
	assert mf.saved is True
	assert "date" not in mf.writes
	assert "images" not in mf.writes
	mock_get_cover.assert_not_called()

	# 2. save_cover skips cleanly when both cover_bytes and cover_url are absent
	d = _make_dl(tmp_path)
	cover_out = tmp_path / "nested" / "Cover.jpg"
	with patch.object(dl_mod, "get_cover") as mock_dl_cover:
		d.save_cover({"cover_url": ""}, cover_out)
	assert not cover_out.exists()
	mock_dl_cover.assert_not_called()

	# 3. Strict SoundCloud hostname matching, get_artist([]), missing trackCount/thumbnail, get_audio_codec empty streams, outtmpl '%' escape
	yt_sc_slug = {"webpage_url": "https://www.youtube.com/watch?v=soundcloud123", "webpage_url_basename": "watch"}
	m_sc = {"webpage_url": "https://m.soundcloud.com/user/track", "webpage_url_basename": "track"}
	with patch.object(d, "get_ydl_extract_info", return_value=yt_sc_slug):
		d.get_download_queue("https://www.youtube.com/watch?v=soundcloud123")
		assert d.soundcloud is False
	with patch.object(d, "get_ydl_extract_info", return_value=m_sc):
		d.get_download_queue("https://m.soundcloud.com/user/track")
		assert d.soundcloud is True
	assert d.get_artist([]) == ""

	d_yt = _make_dl(tmp_path)
	d_yt.ytmusic = MagicMock()
	d_yt.ytmusic.get_album.return_value = {"title": "Al", "artists": [], "tracks": [{}, {}], "year": "2024"}
	wp = {"tracks": [{"videoId": "v1", "title": "Song", "artists": [], "album": {"id": "MPRE1"}, "thumbnail": []}], "lyrics": None}
	tags = d_yt.get_tags(wp, {"release_date": "20240101"})
	assert tags["tracktotal"] == 2
	assert tags["cover_url"] == ""
	assert tags["artist"] == ""

	empty_streams = MagicMock(stdout='{"streams": []}')
	with patch.object(dl_mod.subprocess, "run", return_value=empty_streams):
		with pytest.raises(ValueError, match="No audio stream"):
			d_yt.get_audio_codec(tmp_path / "empty.mp3")

	pct_opts: list[dict] = []

	class FakeYDL:
		def __init__(self, opts):
			pct_opts.append(opts)

		def __enter__(self):
			return self

		def __exit__(self, *args):
			return False

		def download(self, url):
			pass

	with (
		patch.object(dl_mod, "YoutubeDL", FakeYDL),
		patch.object(dl_mod.shutil, "which", return_value="/usr/bin/ffmpeg"),
	):
		d_yt.download_souncloud("https://soundcloud.com/u/t", tmp_path / "100% dir" / "348543105.mp3")
	assert pct_opts[0]["outtmpl"].endswith("100%% dir/348543105.%(ext)s")

	# 4. metadata: dash_split uploader fallback, None title/fulltitle, thumbnail query string + request error, m.soundcloud.com domain
	split_obj = {"artist": [], "title": []}
	metadata_mod.dash_split({"title": "Track - Artist Remix", "uploader": "Remixer"}, "title", split_obj)
	assert split_obj == {"artist": ["Remixer"], "title": ["Track"]}
	assert metadata_mod.youtube_extractor({"title": None, "fulltitle": None})[1]["title"] == []

	class OkRes:
		ok = True

	mock_req = MagicMock()
	mock_req.get.side_effect = [RuntimeError("boom"), OkRes()]
	with patch.object(metadata_mod, "req", mock_req):
		picked = metadata_mod.get_youtube_maxres_thumbnail(
			{
				"thumbnail": "https://fallback",
				"thumbnails": [
					{"url": "https://img/hq.jpg?sqp=1"},
					{"url": "https://img/maxresdefault.jpg?sqp=2"},
				],
			}
		)
	assert picked == "https://img/hq.jpg?sqp=1"

	with patch.object(metadata_mod, "get_1x1_cover"):
		md = metadata_mod.smart_metadata(
			{"title": "SC", "uploader": "User", "webpage_url_domain": "m.soundcloud.com", "upload_date": "20240101", "thumbnail": ""},
			tmp_path,
		)
	assert md["artist"] == "User"
	assert "unsupported domain" not in capsys.readouterr().out

	# 5. musicbrainz: joinphrase fallback to '&' and fetch_song skips blank title / omits empty clauses
	acreds = [
		{"name": "A", "sort-name": "A", "joinphrase": " feat. ", "artist": {"id": "1", "name": "A", "sort-name": "A"}},
		{"name": "B", "sort-name": "B", "artist": {"id": "2", "name": "B", "sort-name": "B"}},
	]
	assert mb_mod.check_artist_match("A & B", acreds) is True

	blank_song = mb_mod.MBSong(title="[MV]", artist="A", album="Al")
	with patch.object(blank_song, "_get_with_retry") as mock_retry:
		blank_song.fetch_song()
	mock_retry.assert_not_called()

	no_album_song = mb_mod.MBSong(title="Song", artist="Artist", album="")
	resp_rec = MagicMock(status_code=200, text='{"recordings": []}', url="u")
	resp_art = MagicMock(status_code=200, text='{"artists": []}', url="u")
	with patch.object(no_album_song, "_get_with_retry", side_effect=[resp_rec, resp_art]) as mock_retry:
		no_album_song.fetch_song()
	assert mock_retry.call_args_list[0].kwargs["params"]["query"] == 'Song AND artist:"Artist"'

	# 6. mbtag skips whitespace-only title/artist cleanly
	blank_handle = MagicMock(title="   ", artist="Artist", album=" ")
	blank_handle.as_dict.return_value = {}
	with patch.object(mbtag_mod, "MediaFile", return_value=blank_handle), patch.object(mbtag_mod.MBSong, "fetch_song") as mock_fetch:
		mbtag_mod.process_song("blank.mp3", 0, 1, False, False)
	mock_fetch.assert_not_called()
	assert "'title' and 'artist' tags are required" in capsys.readouterr().out

	# 7. cli: excluded config keys cannot override CLI, missing track title does not crash, leftover SC temp files are removed
	bad_cfg = tmp_path / "cfg.json"
	bad_cfg.write_text(json.dumps({"urls": ["https://evil.invalid"], "no_config_file": True}), encoding="utf-8")
	seen_urls: list[str] = []
	pre_temp = tmp_path / "existing_tmp"
	pre_temp.mkdir()
	unrelated = pre_temp / "sc_bad.txt"
	unrelated.write_text("keep", encoding="utf-8")

	class CleanupStubDl(dl_mod.Dl):
		def get_download_queue(self, url):
			seen_urls.append(url)
			self.soundcloud = True
			return [{"id": "sc_bad", "url": url}]

		def download_souncloud(self, url, temp_loc):
			(pre_temp / "sc_bad.opus").write_bytes(b"opus")
			(pre_temp / "sc_bad.opus.part").write_bytes(b"part")
			raise RuntimeError("ffmpeg failed")

	runner = CliRunner()
	with (
		patch.object(cli_mod.shutil, "which", return_value="/usr/bin/ffmpeg"),
		patch.object(cli_mod, "Dl", CleanupStubDl),
		patch.object(cli_mod, "smart_metadata", return_value={"title": "T", "artist": "A", "album": "Al", "albumartist": "A", "track": 1, "tracktotal": 1, "year": "2024", "date": "2024-01-01", "cover_url": ""}),
		patch.object(cli_mod, "musicbrainz_enrich_tags", side_effect=lambda t, *a, **kw: t),
	):
		res = runner.invoke(
			cli_mod.cli,
			[
				"--config-location",
				str(bad_cfg),
				"-f",
				str(tmp_path / "out"),
				"-t",
				str(pre_temp),
				"https://soundcloud.com/user/sc_bad",
			],
		)
	assert res.exit_code == 1
	assert seen_urls == ["https://soundcloud.com/user/sc_bad"]
	assert not (pre_temp / "sc_bad.opus").exists()
	assert not (pre_temp / "sc_bad.opus.part").exists()
	assert unrelated.exists()

