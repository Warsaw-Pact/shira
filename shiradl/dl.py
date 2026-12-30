import json
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import urlparse

from yt_dlp import YoutubeDL
from ytmusicapi import YTMusic

from .metadata import clean_title, get_year
from .tagging import MV_SEPARATOR_VISUAL, Tags, get_cover


class Dl:
	def __init__(
		self,
		final_path: Path,
		temp_path: Path,
		cookies_location: Path | None,
		ffmpeg_location: Path,
		itag: str,
		cover_size: int,
		cover_format: str,
		cover_quality: int,
		template_folder: str,
		template_file: str,
		exclude_tags: str | None,
		truncate: int,
		audio_preference: str,
		dump_json: bool = False,
		use_playlist_name: bool = False,
		**kwargs,
	):

		self.ytmusic = YTMusic()
		self.base_final_path = final_path
		self.final_path = final_path
		self.temp_path = temp_path
		self.cookies_location = cookies_location
		self.ffmpeg_location = ffmpeg_location
		sibling_ffprobe = ffmpeg_location.parent / ("ffprobe.exe" if ffmpeg_location.suffix.lower() == ".exe" else "ffprobe")
		self.ffprobe_location = sibling_ffprobe if sibling_ffprobe.exists() else Path("ffprobe")
		self.itag = itag
		self.cover_size = cover_size
		self.cover_format = cover_format
		self.cover_quality = cover_quality
		self.template_folder = template_folder
		self.template_file = template_file
		self.audio_preference = audio_preference
		self.exclude_tags = [i.lower() for i in exclude_tags.split(",")] if exclude_tags is not None else []
		self.truncate = None if truncate is not None and truncate <= 4 else truncate

		self.dump_json = dump_json
		self.tags: Tags | None = None
		self.soundcloud = False
		self.default_ydl_opts = {"progress": True, "quiet": True, "no_warnings": True, "fixup": "never", "js_runtimes": {"node": {}}}
		self.use_playlist_name = use_playlist_name

	def get_ydl_extract_info(self, url) -> dict:
		ydl_opts: dict = {"quiet": True, "no_warnings": True, "extract_flat": True, "js_runtimes": {"node": {}}}
		if self.cookies_location is not None:
			ydl_opts["cookiefile"] = str(self.cookies_location)
		with YoutubeDL(ydl_opts) as ydl:
			info = ydl.extract_info(url, download=False)
			if info is None:
				raise Exception(f"Failed to extract info for {url}")
			return info

	def get_download_queue(self, url):
		self.soundcloud = False
		self.final_path = self.base_final_path
		url = url.split("&")[0]
		download_queue: list[dict] = []
		ydl_extract_info: dict = self.get_ydl_extract_info(url)

		if self.dump_json:
			# audio_formats = [ x for x in ydl_extract_info["formats"] if "acodec" in x and x["acodec"] != "none" ]
			# audio_formats = sorted(audio_formats, key = lambda x: x["quality"], reverse=True)

			with open("info.json", "w", encoding="utf8") as f:
				json.dump(ydl_extract_info, f, indent=4, ensure_ascii=False)

		webpage_url = ydl_extract_info.get("webpage_url", "")
		basename = ydl_extract_info.get("webpage_url_basename", "")
		host = (urlparse(webpage_url).hostname or "").lower()
		if host == "soundcloud.com" or host.endswith(".soundcloud.com"):
			if self.base_final_path == Path("./YouTube Music"):
				self.final_path = Path("./SoundCloud")
			self.soundcloud = True
		if "MPREb_" in basename and ydl_extract_info.get("url"):
			ydl_extract_info = self.get_ydl_extract_info(ydl_extract_info["url"])
			basename = ydl_extract_info.get("webpage_url_basename", "")
		if ydl_extract_info.get("_type") == "playlist" or "playlist" in basename:
			if self.use_playlist_name:
				playlist_name = ydl_extract_info.get("title", "Unknown Playlist")
				self.final_path = self.final_path / self.get_sanizated_string(playlist_name, True)
			download_queue.extend(entry for entry in (ydl_extract_info.get("entries") or []) if entry is not None)
		elif "watch" in basename or self.soundcloud:
			download_queue.append(ydl_extract_info)
		return download_queue

	def get_artist(self, artist_list):
		if not artist_list:
			return ""
		if len(artist_list) == 1:
			return artist_list[0]["name"]
		return ", ".join([i["name"] for i in artist_list][:-1]) + f' & {artist_list[-1]["name"]}'

	def get_ytmusic_watch_playlist(self, video_id):
		if self.soundcloud:
			return None
		ytmusic_watch_playlist = self.ytmusic.get_watch_playlist(video_id)
		if ytmusic_watch_playlist is None or isinstance(ytmusic_watch_playlist, str):
			raise Exception(f"Track is not available (None or string) {video_id}")
		tracks = ytmusic_watch_playlist.get("tracks") or []
		if not tracks:
			raise Exception(f"Track is not available {video_id}")
		if not tracks[0].get("length") and tracks[0].get("album"): # type: ignore
			raise Exception(f"Track is not available {video_id}")
		if not tracks[0].get("album"): # type: ignore
			return None
		return ytmusic_watch_playlist

	def search_track(self, title):
		return self.ytmusic.search(title, "songs")[0]["videoId"]

	def get_ytmusic_album(self, browse_id):
		return self.ytmusic.get_album(browse_id)

	def get_tags(self, ytmusic_watch_playlist, track: dict[str, str | int]) -> Tags:
		video_id = ytmusic_watch_playlist["tracks"][0]["videoId"]
		if self.tags is not None and self.tags.get("comments") == f"https://music.youtube.com/watch?v={video_id}":
			return self.tags
		return self.__collect_tags(ytmusic_watch_playlist, track)

	def __collect_tags(self, ytmusic_watch_playlist, track: dict[str, str | int]):
		"""collects tag information into self.tags"""
		video_id = ytmusic_watch_playlist["tracks"][0]["videoId"]
		ytmusic_album: dict = self.ytmusic.get_album(ytmusic_watch_playlist["tracks"][0]["album"]["id"])
		_year, _date = get_year(track, ytmusic_album)
		track_info = ytmusic_watch_playlist["tracks"][0]
		thumbnails = track_info.get("thumbnail") or []
		cover_url = (
			f'{thumbnails[0]["url"].split("=")[0]}'
			+ f'=w{self.cover_size}-l{self.cover_quality}-{"rj" if self.cover_format == "jpg" else "rp"}'
			if thumbnails and thumbnails[0].get("url")
			else ""
		)
		tags: Tags = {
			"title": clean_title(track_info["title"]),
			"album": ytmusic_album["title"],
			"albumartist": self.get_artist(ytmusic_album["artists"]),
			"artist": self.get_artist(track_info["artists"]),
			"comments": f"https://music.youtube.com/watch?v={video_id}",
			"track": 1,
			"tracktotal": ytmusic_album.get("trackCount") or len(ytmusic_album.get("tracks") or []) or 1,
			"date": _date,
			"year": _year,
			"cover_url": cover_url,
		}

		audio_playlist_id = ytmusic_album.get("audioPlaylistId")
		if audio_playlist_id:
			entries = self.get_ydl_extract_info(f"https://www.youtube.com/playlist?list={audio_playlist_id}").get("entries") or []
			for i, video in enumerate(entries):
				if video and video.get("id") == video_id:
					tags["track"] = i + 1
					break

		if ytmusic_watch_playlist.get("lyrics"):
			lyrics_data = self.ytmusic.get_lyrics(ytmusic_watch_playlist["lyrics"])
			if lyrics_data is not None and "lyrics" in lyrics_data:
				tags["lyrics"] = lyrics_data["lyrics"]

		self.tags = tags
		return self.tags

	def get_sanizated_string(self, dirty_string, is_folder):
		dirty_string = re.sub(r'[\\/:*?"<>|;]', "_", dirty_string)
		if is_folder:
			dirty_string = dirty_string[: self.truncate].strip()
			if dirty_string.endswith("."):
				dirty_string = dirty_string[:-1] + "_"
		else:
			if self.truncate is not None:
				dirty_string = dirty_string[: self.truncate - 4]
		return dirty_string.strip()

	def get_temp_location(self, song_id):
		if self.soundcloud:
			return self.temp_path / f"{song_id}.mp3"
		return self.temp_path / f"{song_id}.m4a"

	def get_fixed_location(self, song_id):
		if self.soundcloud:
			return self.temp_path / f"{song_id}_fixed.mp3"
		return self.temp_path / f"{song_id}_fixed.m4a"

	def get_final_location(self, tags, extension = ".m4a", is_single = False, single_folders = False):
		final_location_folder = self.template_folder.split("/")
		final_location_file = self.template_file.split("/")

		if is_single and not single_folders and self.template_folder.endswith("/{album}"):
			folder = self.template_folder[:-8]
			if len(folder.strip()) == 0:
				folder = "./"
			final_location_folder = folder.split("/")
			if (self.template_file.startswith("{track:02d} ")):
				locfile = self.template_file[12:]
				final_location_file = ["{title}"] if locfile.strip() == "" else locfile.split("/")

		filename_safe_tags: dict[str, str] = {}
		for k, v in tags.items(): # join artists with & so filenames aren't like ['Artist1', 'Artist2'] but rather Artist1 & Artist2
			if k in ("cover", "cover_bytes"):
				continue
			if isinstance(v, list):
				parts: list[str] = []
				for vv in v:
					if isinstance(vv, (bytes, bytearray)):
						try:
							parts.append(vv.decode("utf-8"))
						except UnicodeDecodeError:
							continue
					else:
						parts.append(str(vv))
				filename_safe_tags[k] = MV_SEPARATOR_VISUAL.join(parts)
			elif isinstance(v, (bytes, bytearray)):
				try:
					filename_safe_tags[k] = v.decode("utf-8")
				except UnicodeDecodeError:
					continue
			else:
				filename_safe_tags[k] = v

		# pprint(filename_safe_tags)

		final_location_folder = [self.get_sanizated_string(i.format(**filename_safe_tags), True) for i in final_location_folder]
		final_location_file = [self.get_sanizated_string(i.format(**filename_safe_tags), True) for i in final_location_file[:-1]] + [
			self.get_sanizated_string(final_location_file[-1].format(**filename_safe_tags), False) + extension
		]
		return self.final_path.joinpath(*final_location_folder).joinpath(*final_location_file)

	def get_cover_location(self, final_location):
		return final_location.parent / f"Cover.{self.cover_format}"

	def stub_download(self, temp_location: Path):
		"""Create a minimal silent audio stub for metadata-only testing."""
		temp_location.parent.mkdir(parents=True, exist_ok=True)
		codec = "libmp3lame" if self.soundcloud else "aac"
		subprocess.run(
			[
				str(self.ffmpeg_location), "-y", "-loglevel", "error",
				"-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
				"-t", "0.1", "-c:a", codec, str(temp_location),
			],
			check=True,
		)

	def download(self, video_id, temp_location):
		fmt = "141/140/bestaudio[ext=m4a]/bestaudio" if not self.itag or self.itag == "auto" else self.itag
		ydl_opts = {**self.default_ydl_opts, "format": fmt, "outtmpl": str(temp_location)}

		if self.cookies_location is not None:
			ydl_opts["cookiefile"] = str(self.cookies_location)
		with YoutubeDL(ydl_opts) as ydl:
			ydl.download("https://music.youtube.com/watch?v=" + video_id)

	def download_souncloud(self, url, temp_location):
		# Prefer SoundCloud's MP3 stream when available; otherwise fall back to the
		# best available audio stream and convert it to MP3 so cli.py always gets .mp3.
		temp_path = Path(temp_location)
		ydl_opts: dict = {
			**self.default_ydl_opts,
			"format": "bestaudio[ext=mp3]/bestaudio/best",
			"outtmpl": str(temp_path.with_suffix("")).replace("%", "%%") + ".%(ext)s",
			"postprocessors": [
				{
					"key": "FFmpegExtractAudio",
					"preferredcodec": "mp3",
					"preferredquality": "0",
				}
			],
		}
		ffmpeg_bin = shutil.which(str(self.ffmpeg_location))
		if ffmpeg_bin:
			ydl_opts["ffmpeg_location"] = ffmpeg_bin

		if self.cookies_location is not None:
			ydl_opts["cookiefile"] = str(self.cookies_location)
		with YoutubeDL(ydl_opts) as ydl:
			ydl.download(url)

	def fixup(self, temp_location, fixed_location):
		fixup = [self.ffmpeg_location, "-y", "-loglevel", "error", "-i", temp_location]
		codec = self.get_audio_codec(temp_location)
		is_mp4_container = Path(fixed_location).suffix.lower() in {".m4a", ".mp4", ".mov"}
		if codec == "opus" and is_mp4_container:
			fixup.extend(["-f", "mp4"])
		if is_mp4_container:
			fixup.extend(["-movflags", "+faststart"])
		subprocess.run([*fixup, "-c", "copy", fixed_location], check=True)

	def move_to_final_location(self, fixed_location, final_location):
		final_location.parent.mkdir(parents=True, exist_ok=True)
		shutil.move(fixed_location, final_location)

	def save_cover(self, tags, cover_location):
		cover_url = tags.get("cover_url") or ""
		cover_bytes = tags.get("cover_bytes") or (get_cover(cover_url) if cover_url else None)
		if not cover_bytes:
			return
		cover_location.parent.mkdir(parents=True, exist_ok=True)
		with open(cover_location, "wb") as f:
			f.write(cover_bytes)

	def cleanup(self):
		shutil.rmtree(self.temp_path)  ## this can delete something important if the temp_path is set to a wrong location, so be careful with this

	def get_audio_codec(self, file_path):
		"""Use ffprobe to extract the audio codec of the given file."""
		cmd = [
			str(self.ffprobe_location),
			"-v", "error",
			"-select_streams", "a:0",
			"-show_entries", "stream=codec_name",
			"-of", "json",
			str(file_path)
		]
		# Run ffprobe and parse output
		result = subprocess.run(cmd, capture_output=True, text=True, check=True)
		codec_info = json.loads(result.stdout)
		streams = codec_info.get("streams") or []
		if not streams:
			raise ValueError(f"No audio stream found in {file_path}")
		# Extract and return codec name
		return streams[0]["codec_name"]
