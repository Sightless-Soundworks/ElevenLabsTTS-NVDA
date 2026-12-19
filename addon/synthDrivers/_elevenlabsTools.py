# -*- coding: utf-8 -*-
# The ElevenLabs Tools dialog, opened from NVDA's Tools menu, with a tab for each
# tool that uses ElevenLabs.
#
# The leading underscore keeps NVDA from listing this module as a synthesizer.

import ctypes
import json
import os
import random
import re
import shutil
import struct
import tempfile
import textwrap
import threading

import api
import config
import gui
import languageHandler
import ui
import wx
from gui import guiHelper
from logHandler import log
from synthDrivers import _elevenlabsApi as _api
from synthDrivers import _elevenlabsSettings as _settings

try:
	import addonHandler

	# Installs _ for the add-on's own translations in locale.
	addonHandler.initTranslation()
except Exception:
	log.debugWarning("ElevenLabs: translations unavailable", exc_info=True)

# MessageDialog was added in NVDA 2025.1; older versions use gui.messageBox.
try:
	from gui.message import DefaultButton, DialogType, MessageDialog, ReturnCode
except ImportError:
	MessageDialog = None

# Translators: title of the ElevenLabs Tools dialog, and of its messages.
TITLE = _("ElevenLabs Tools")
# Offered when choosing a file to send. ElevenLabs takes other formats too.
MEDIA_EXTENSIONS = (
	"*.mp3;*.wav;*.m4a;*.aac;*.flac;*.ogg;*.opus;*.wma;*.webm;*.mp4;*.mov;*.mkv;*.avi;*.wmv"
)
# Speech to text models, newest first.
SPEECH_TO_TEXT_MODELS = (
	("scribe_v3", "Scribe v3"),
	("scribe_v2", "Scribe v2"),
)
# Subtitles: a cue ends with a sentence once it lasts this long, and never lasts
# longer or holds more characters than this, i.e. two lines.
SUBTITLE_MIN_SECONDS = 1.0
SUBTITLE_MAX_SECONDS = 6.0
SUBTITLE_MAX_CHARS = 84
SUBTITLE_LINE_CHARS = 42
# A pause this long between words starts a new cue.
SUBTITLE_PAUSE_SECONDS = 1.0

# Voice changer models, if the account's list can't be read.
VOICE_CHANGER_MODELS = (
	("eleven_voice_changer_v2", "Voice Changer v2"),
	("eleven_multilingual_sts_v2", "Voice Changer v1 Multilingual"),
)
# A recording longer than this is sent in parts, as ElevenLabs takes 5 minutes at once.
# A part is at most VOICE_CHANGER_PART_SECONDS long, and a WAV part ends at the quietest
# moment in its last VOICE_CHANGER_PART_SEARCH_SECONDS.
VOICE_CHANGER_MAX_SECONDS = 300
VOICE_CHANGER_PART_SECONDS = 290
VOICE_CHANGER_PART_SEARCH_SECONDS = 20
# The voice_settings v1 takes; v2 has settings of its own.
VOICE_CHANGER_V1_SETTINGS = ("stability", "similarity_boost", "style", "use_speaker_boost")
# The accents Voice Changer v2 can give a voice instead of its own.
VOICE_CHANGER_ACCENTS = (
	# Translators: an accent Voice Changer v2 can give a voice.
	("american", _("American")),
	# Translators: an accent Voice Changer v2 can give a voice.
	("british", _("British")),
	# Translators: an accent Voice Changer v2 can give a voice.
	("australian", _("Australian")),
	# Translators: an accent Voice Changer v2 can give a voice.
	("canadian", _("Canadian")),
	# Translators: an accent Voice Changer v2 can give a voice.
	("indian", _("Indian")),
	# Translators: an accent Voice Changer v2 can give a voice.
	("nigerian", _("Nigerian")),
	# Translators: an accent Voice Changer v2 can give a voice.
	("scottish", _("Scottish")),
	# Translators: an accent Voice Changer v2 can give a voice.
	("south_african", _("South African")),
)
# Voice Changer v2 shifts singing by at most this many semitones either way.
VOICE_CHANGER_MAX_SEMITONES = 24
# Sound effect models, newest first.
SOUND_EFFECT_MODELS = (
	("eleven_text_to_sound_v3", "Eleven Text to Sound v3"),
	("eleven_text_to_sound_v2", "Eleven Text to Sound v2"),
)
# The longest sound effect ElevenLabs makes, in seconds.
SOUND_EFFECT_MAX_SECONDS = 30
# Audio formats asked for, best first: WAV where the plan allows it, else MP3, which
# every plan gets at 128 kbps. The plan decides, not always by rate, so when the format
# is refused the next one is tried, and the one that works is remembered.
AUDIO_FORMATS = (
	"wav_48000",
	"wav_44100",
	"wav_32000",
	"wav_24000",
	"wav_22050",
	"wav_16000",
	"mp3_44100_192",
	"mp3_44100_128",
)
# Extensions for the audio types an endpoint without output_format answers with;
# others are taken to be MP3.
AUDIO_EXTENSIONS = {"audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/wav": "wav", "audio/x-wav": "wav"}
# Text to audio: the most characters sent at once, fewer if the model takes fewer,
# and how much of the text around them is sent along so the reading flows on.
TEXT_PART_CHARS = 3000
TEXT_CONTEXT_CHARS = 1000

# How closely a sound effect follows its description unless changed, in percent.
SOUND_EFFECT_INFLUENCE = 30
# The most speakers speech to text can tell apart.
SPEECH_TO_TEXT_MAX_SPEAKERS = 32
# Ways speech to text can write numbers; only v3 takes a choice.
NUMBER_FORMATS = (
	# Translators: a choice for how numbers are written in a transcript.
	(None, _("Automatic")),
	# Translators: a choice for how numbers are written in a transcript, e.g. 42.
	("digits", _("Digits")),
	# Translators: a choice for how numbers are written in a transcript, e.g. forty-two.
	("words", _("Words")),
)

# Dubbing models, newest first.
DUBBING_MODELS = (
	("dubbing_v2.5", "Dubbing v2.5"),
	("dubbing_v2", "Dubbing v2"),
	("dubbing_v1", "Dubbing v1"),
)
# How much a dub sounds like the speakers unless changed, from 0 to 10.
DUBBING_SIMILARITY = 7
# Seconds between asking ElevenLabs how a dub is going.
DUBBING_POLL_SECONDS = 5

# The open dialog, so a second one isn't opened.
_dialog = None


def show():
	"""Opens the dialog, or moves to it if it's already open."""
	global _dialog
	if _dialog:
		_dialog.Raise()
		_dialog.SetFocus()
		return
	gui.mainFrame.prePopup()
	try:
		_dialog = ToolsDialog(gui.mainFrame)
		_dialog.Show()
	finally:
		gui.mainFrame.postPopup()


def closeForExit():
	"""Closes the dialog without asking, as a question would keep NVDA from exiting."""
	if _dialog:
		_dialog.close()


def confirm(parent, message):
	"""True if the user answers yes to message."""
	if MessageDialog is not None:
		return MessageDialog.confirm(message, TITLE, parent=parent) == ReturnCode.OK
	return gui.messageBox(message, TITLE, wx.YES_NO | wx.ICON_QUESTION, parent) == wx.YES


def showError(parent, message):
	if MessageDialog is not None:
		MessageDialog(
			parent, message, TITLE, dialogType=DialogType.ERROR, buttons=(DefaultButton.OK,)
		).ShowModal()
	else:
		gui.messageBox(message, TITLE, wx.OK | wx.ICON_ERROR, parent)


class _ToolFailed(Exception):
	"""A job that ElevenLabs couldn't do, though the request went through; str(error) is
	the message for the user."""

	def __init__(self, message, outOfCredits=False):
		super().__init__(message)
		self.outOfCredits = outOfCredits


def _creditsMessage(detail, isFile):
	"""A message for the user that the account has too few credits, with ElevenLabs' explanation."""
	if isFile:
		# Translators: shown when the account has too few credits for a file;
		# ElevenLabs' explanation follows.
		message = _(
			"There aren't enough credits on your ElevenLabs account to process this file. "
			"Add more, or wait a moment if automatic top-up is on, and try again."
		)
	else:
		# Translators: shown when the account has too few credits for a text or a sound effect;
		# ElevenLabs' explanation follows.
		message = _(
			"There aren't enough credits on your ElevenLabs account for this. "
			"Add more, or wait a moment if automatic top-up is on, and try again."
		)
	return f"{message} {detail}" if detail else message


def _errorMessage(error, isFile=False):
	"""A message for the user about an ApiError, with ElevenLabs' own explanation."""
	if error.outOfCredits:
		return _creditsMessage(error.detail, isFile)
	detail = f" {error.detail}" if error.detail else ""
	if error.status is None:
		# Translators: shown when ElevenLabs can't be reached; the reason follows.
		return _("ElevenLabs could not be reached.") + detail
	if error.status in (401, 403):
		# Translators: shown when ElevenLabs refuses the API key for a tool, e.g. "...(HTTP 401)...";
		# ElevenLabs' explanation follows.
		message = _(
			"ElevenLabs refused the API key (HTTP {status}). If the key's permissions are "
			"restricted, allow this tool for it on the ElevenLabs website."
		)
	else:
		# Translators: shown when a tool's request fails, e.g. "...(HTTP 422)."; ElevenLabs' explanation follows.
		message = _("ElevenLabs returned an error (HTTP {status}).")
	return message.format(status=error.status) + detail


def _writeText(path, text):
	"""Saves text as UTF-8 with Windows line breaks, which every player and editor reads."""
	with open(path, "w", encoding="utf-8", newline="\r\n") as file:
		file.write(text)


def _tempPath(extension):
	"""The path of a new, empty temporary file."""
	handle, path = tempfile.mkstemp(prefix="elevenlabs-", suffix=f".{extension}")
	os.close(handle)
	return path


def _isLink(source):
	return re.match(r"https?://", source, re.IGNORECASE) is not None


def _sourceName(source):
	"""What the result of a file or link is named after."""
	return "ElevenLabs" if _isLink(source) else os.path.splitext(os.path.basename(source))[0]


def _freeName(folder, name, extensions):
	"""name, with a number if folder already has a file called that with one of extensions."""
	free = name
	number = 1
	while any(os.path.exists(os.path.join(folder, f"{free}.{extension}")) for extension in extensions):
		number += 1
		free = f"{name} ({number})"
	return free


# Commas in the scripts the add-on is translated into.
_COMMAS = ",،、，፣၊"


def _terms(text):
	"""The words and phrases in text, which are separated by commas."""
	return [term.strip() for term in re.split(f"[{_COMMAS}]", text) if term.strip()]


def _languages():
	"""The driver's languages as (id, name), named and sorted as in the voice settings."""
	from synthDrivers.elevenlabs import LANGUAGES, _languageName

	languages = sorted(
		((langId, _languageName(langId, name)) for langId, name in LANGUAGES.items() if langId != "auto"),
		key=lambda item: item[1].lower(),
	)
	return [("auto", _languageName("auto", LANGUAGES["auto"]))] + languages


def _synthSetting(name):
	"""A setting of the ElevenLabs synthesizer in NVDA's configuration, or None if unset."""
	try:
		return config.conf["speech"]["elevenlabs"][name]
	except Exception:
		return None


def _textParts(text, limit):
	"""text in parts of at most limit characters, ending with a sentence where possible."""
	sentences = [s for s in re.split(r"(?<=[.!?\u2026\u3002\uff01\uff1f])\s+|\n+", text) if s.strip()]
	parts = []
	current = ""
	for sentence in sentences:
		while len(sentence) > limit:
			# A sentence too long on its own is cut at a space, or anywhere without one.
			cut = sentence.rfind(" ", 0, limit)
			if cut <= 0:
				cut = limit
			if current:
				parts.append(current)
				current = ""
			parts.append(sentence[:cut])
			sentence = sentence[cut:].lstrip()
		if current and len(current) + 1 + len(sentence) > limit:
			parts.append(current)
			current = ""
		current = f"{current} {sentence}" if current else sentence
	if current:
		parts.append(current)
	return parts


class _Player:
	"""Plays an audio file with Windows' MCI, which plays MP3 too, one file at a time.
	Called on the GUI thread only, as MCI wants its commands from one thread."""

	ALIAS = "elevenLabsTools"

	def __init__(self):
		self.path = None

	def _send(self, command):
		answer = ctypes.create_unicode_buffer(128)
		error = ctypes.windll.winmm.mciSendStringW(command, answer, len(answer), None)
		if error:
			raise OSError(f"MCI error {error} for {command!r}")
		return answer.value

	def play(self, path):
		self.stop()
		self._send(f'open "{path}" type mpegvideo alias {self.ALIAS}')
		self.path = path
		self._send(f"play {self.ALIAS}")

	def isPlaying(self, path):
		if self.path != path:
			return False
		try:
			return self._send(f"status {self.ALIAS} mode") == "playing"
		except OSError:
			return False

	def stop(self):
		if self.path is None:
			return
		self.path = None
		try:
			self._send(f"close {self.ALIAS}")
		except OSError:
			log.debugWarning("ElevenLabs: could not stop playing", exc_info=True)


_player = _Player()


class _Account:
	"""The account's voices and models, read in the background once per dialog, for the
	tabs that need them. Each voice is a dict with id, name and builtIn."""

	def __init__(self):
		self._lock = threading.Lock()
		self._callbacks = []
		self._started = False
		self.voices = None
		self.models = None
		# The plan, which decides the audio formats; None if unknown.
		self.tier = None
		# Why they couldn't be read, for the user.
		self.error = None

	def whenLoaded(self, callback):
		"""Calls callback(account) on the GUI thread once the account is read, or has failed."""
		with self._lock:
			done = self.voices is not None or self.error is not None
			if not done:
				self._callbacks.append(callback)
				start = not self._started
				self._started = True
		if done:
			wx.CallAfter(callback, self)
		elif start:
			threading.Thread(target=self._load, name="ElevenLabsToolsAccount", daemon=True).start()

	def _load(self):
		from synthDrivers.elevenlabs import _alphabetical

		voices = models = error = tier = None
		key = _settings.getApiKey()
		if not key:
			error = _("Add an API key in the ElevenLabs TTS category of NVDA's settings first.")
		else:
			try:
				data = _api.getJson("/v1/voices", key)
				models = _api.getJson("/v1/models", key)
				voices = [
					{
						"id": voice["voice_id"],
						"name": voice.get("name") or voice["voice_id"],
						"builtIn": (voice.get("category") or "").lower() == "premade",
					}
					for voice in data.get("voices", ()) if voice.get("voice_id")
				]
				# As in the voice settings: ElevenLabs' own first, each in alphabetical order.
				voices.sort(key=lambda voice: (not voice["builtIn"], _alphabetical(voice["name"])))
				models = [model for model in models if isinstance(model, dict) and model.get("model_id")]
				try:
					tier = str(_api.getJson("/v1/user/subscription", key).get("tier") or "") or None
				except Exception as e:
					# Not needed for the tools; without it, the remembered format is trusted.
					log.debugWarning(f"ElevenLabs: could not read the subscription. {e}")
			except Exception as e:
				log.warning(f"ElevenLabs: could not read the voices and models. {e}")
				# Translators: shown when a tool can't read the account's voices; the reason follows.
				error = _("The voices could not be loaded.") + " " + (
					_errorMessage(e) if isinstance(e, _api.ApiError) else str(e)
				)
		with self._lock:
			self.voices, self.models, self.error, self.tier = voices, models, error, tier
			callbacks = self._callbacks
			self._callbacks = []
		for callback in callbacks:
			wx.CallAfter(callback, self)

	def shownVoices(self):
		"""The voices of the types chosen in the ElevenLabs TTS settings, or all if none is."""
		voiceTypes = _settings.get("voiceTypes", _settings.VOICES_ALL)
		if voiceTypes not in (_settings.VOICES_BUILT_IN, _settings.VOICES_CUSTOM):
			return self.voices
		builtIn = voiceTypes == _settings.VOICES_BUILT_IN
		return [voice for voice in self.voices if voice["builtIn"] == builtIn] or self.voices

	def modelsFor(self, capability):
		"""The models with capability, e.g. can_do_text_to_speech, as (id, name)."""
		return [
			(model["model_id"], model.get("name") or model["model_id"])
			for model in self.models or () if model.get(capability)
		]

	def partLimit(self, modelId):
		"""The most characters to send modelId at once."""
		for model in self.models or ():
			if model.get("model_id") == modelId and model.get("maximum_text_length_per_request"):
				return min(TEXT_PART_CHARS, int(model["maximum_text_length_per_request"]))
		return TEXT_PART_CHARS

	def findVoice(self, name, current):
		"""The voice a voice tag names, found as the synthesizer finds it, or current."""
		wanted = name.casefold()
		for voice in self.voices:
			if voice["name"].casefold() == wanted or voice["id"] == name:
				return voice["id"]
		# A tag may give only the start of a name, e.g. Marc for "Marc - calm narrator".
		for voice in self.voices:
			folded = voice["name"].casefold()
			if folded.startswith(wanted) and not folded[len(wanted):len(wanted) + 1].isalnum():
				return voice["id"]
		log.warning(f"ElevenLabs: no voice on this account is named {name!r}, so its voice tag is ignored.")
		return current

	def randomVoice(self, current):
		"""A random shown voice other than current, or current if there is none."""
		others = [voice["id"] for voice in self.shownVoices() if voice["id"] != current]
		return random.choice(others) if others else current


def _isVoiceChangerV2(modelId):
	"""Whether modelId is Voice Changer v2 or later, which takes the mode, pitch, accent,
	melody and cadence settings that v1 refuses."""
	match = re.fullmatch(r"eleven_voice_changer_v(\d+)", modelId or "")
	return bool(match) and int(match.group(1)) >= 2


def _wavFormat(file):
	"""(fmt chunk, offset of the samples, their length) of the open WAV file, or None if
	it isn't PCM."""
	header = file.read(12)
	if header[:4] != b"RIFF" or header[8:12] != b"WAVE":
		return None
	fileSize = os.fstat(file.fileno()).st_size
	fmt = None
	while True:
		chunk = file.read(8)
		if len(chunk) < 8:
			return None
		chunkId, size = chunk[:4], struct.unpack("<I", chunk[4:])[0]
		start = file.tell()
		if chunkId == b"fmt ":
			fmt = file.read(size)
		elif chunkId == b"data":
			if fmt is None or len(fmt) < 16:
				return None
			formatTag, channels, rate, byteRate, blockAlign, bits = struct.unpack("<HHIIHH", fmt[:16])
			# 0xFFFE is WAVE_FORMAT_EXTENSIBLE, which carries PCM too.
			if formatTag not in (1, 0xFFFE) or not blockAlign or not byteRate:
				return None
			# A size that doesn't fit was written before the length was known.
			if not 0 < size <= fileSize - start:
				size = fileSize - start
			return fmt, start, size - size % blockAlign
		file.seek(start + size + (size & 1))


def _quietestBlock(file, fmt, start, end):
	"""The block, counted from start, in the middle of the quietest 50 ms between start
	and end. Only 16-bit audio is measured, by its first channel; other audio is cut at end."""
	channels, rate, byteRate, blockAlign, bits = struct.unpack("<HIIHH", fmt[2:16])
	if bits != 16:
		return (end - start) // blockAlign
	step = max(blockAlign, byteRate // 20 // blockAlign * blockAlign)
	file.seek(start)
	data = file.read(end - start)
	best = None
	for offset in range(0, len(data) - step + 1, step):
		window = data[offset:offset + step]
		samples = struct.unpack(f"<{len(window) // 2}h", window)[::channels]
		loudness = sum(abs(sample) for sample in samples)
		# The latest of equally quiet moments, so parts are as long as they may be.
		if best is None or loudness <= best[0]:
			best = (loudness, offset + step // 2 // blockAlign * blockAlign)
	return (best[1] if best else end - start) // blockAlign


def _splitWav(path, folder):
	"""path cut into WAV files in folder, each short enough for the voice changer; [] if
	it is short enough already, and None if it isn't a WAV file this can cut."""
	with open(path, "rb") as file:
		found = _wavFormat(file)
		if found is None:
			return None
		fmt, start, size = found
		channels, rate, byteRate, blockAlign, bits = struct.unpack("<HIIHH", fmt[2:16])
		if size <= VOICE_CHANGER_MAX_SECONDS * byteRate:
			return []
		partBytes = VOICE_CHANGER_PART_SECONDS * byteRate // blockAlign * blockAlign
		searchBytes = VOICE_CHANGER_PART_SEARCH_SECONDS * byteRate // blockAlign * blockAlign
		cuts = []
		position = 0
		while size - position > partBytes:
			end = position + partBytes
			block = _quietestBlock(file, fmt, start + end - searchBytes, start + end)
			cut = end - searchBytes + block * blockAlign
			cuts.append(cut)
			position = cut
		paths = []
		position = 0
		for number, cut in enumerate(cuts + [size], 1):
			partPath = os.path.join(folder, f"part{number}.wav")
			length = cut - position
			with open(partPath, "wb") as part:
				part.write(b"RIFF" + struct.pack("<I", 4 + 8 + len(fmt) + 8 + length) + b"WAVE")
				part.write(b"fmt " + struct.pack("<I", len(fmt)) + fmt)
				part.write(b"data" + struct.pack("<I", length))
				file.seek(start + position)
				remaining = length
				while remaining:
					chunk = file.read(min(remaining, _api.CHUNK_SIZE * 16))
					if not chunk:
						break
					part.write(chunk)
					remaining -= len(chunk)
			paths.append(partPath)
			position = cut
		return paths


# MPEG audio frame header tables: bitrates in kbit/s by version and layer, and sample rates.
_MP3_BITRATES = {
	(1, 1): (0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448),
	(1, 2): (0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384),
	(1, 3): (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
	(2, 1): (0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256),
	(2, 2): (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160),
}
_MP3_RATES = {1: (44100, 48000, 32000), 2: (22050, 24000, 16000), 2.5: (11025, 12000, 8000)}


def _mp3Frame(header):
	"""(length in bytes, seconds) of the MPEG audio frame that header, 4 bytes, starts, or None."""
	value = struct.unpack(">I", header)[0]
	if value >> 21 != 0x7FF:
		return None
	versionBits, layerBits = (value >> 19) & 3, (value >> 17) & 3
	bitrateIndex, rateIndex, padding = (value >> 12) & 15, (value >> 10) & 3, (value >> 9) & 1
	if versionBits == 1 or layerBits == 0 or bitrateIndex in (0, 15) or rateIndex == 3:
		return None
	version = {3: 1, 2: 2, 0: 2.5}[versionBits]
	layer = 4 - layerBits
	# MPEG-2 and 2.5 share one table for layers 2 and 3.
	table = (1, layer) if version == 1 else (2, 1 if layer == 1 else 2)
	bitrate = _MP3_BITRATES[table][bitrateIndex] * 1000
	rate = _MP3_RATES[version][rateIndex]
	if layer == 1:
		return (12 * bitrate // rate + padding) * 4, 384 / rate
	samples = 576 if layer == 3 and version != 1 else 1152
	return samples // 8 * bitrate // rate + padding, samples / rate


def _splitMp3(path, folder):
	"""path cut at frames into MP3 files in folder, each short enough for the voice changer;
	[] if it is short enough already, and None if its frames can't be followed."""
	with open(path, "rb") as file:
		data = file.read()
	position = 0
	# An ID3v2 tag at the start says how long it is.
	if data[:3] == b"ID3" and len(data) >= 10:
		size = data[6:10]
		position = 10 + (size[0] << 21 | size[1] << 14 | size[2] << 7 | size[3])
	cuts = [position]
	seconds = 0.0
	total = 0.0
	while position + 4 <= len(data):
		frame = _mp3Frame(data[position:position + 4])
		if frame is None:
			# A tag or padding at the end; anything earlier means it isn't plain MP3.
			if data[position:position + 3] == b"TAG" or not data[position:].strip(b"\0"):
				break
			return None
		length, duration = frame
		# A Xing, Info or VBRI frame first gives the whole file's length, which a part mustn't carry.
		if total == 0 and any(tag in data[position + 4:position + 40] for tag in (b"Xing", b"Info", b"VBRI")):
			position += length
			cuts[0] = position
			continue
		if seconds + duration > VOICE_CHANGER_PART_SECONDS:
			cuts.append(position)
			seconds = 0.0
		seconds += duration
		total += duration
		position += length
	if total <= VOICE_CHANGER_MAX_SECONDS:
		return []
	cuts.append(min(position, len(data)))
	paths = []
	for number, (begin, end) in enumerate(zip(cuts, cuts[1:]), 1):
		partPath = os.path.join(folder, f"part{number}.mp3")
		with open(partPath, "wb") as part:
			part.write(data[begin:end])
		paths.append(partPath)
	return paths


def _splitRecording(path, folder):
	"""path cut into parts in folder that the voice changer takes; [] if it needn't be.
	Only WAV and MP3 can be cut, without decoding them; other recordings are sent whole."""
	extension = os.path.splitext(path)[1].lower()
	try:
		if extension == ".wav":
			parts = _splitWav(path, folder)
		elif extension == ".mp3":
			parts = _splitMp3(path, folder)
		else:
			return []
	except (OSError, struct.error):
		log.debugWarning(f"ElevenLabs: could not cut {path} into parts", exc_info=True)
		return []
	if parts is None:
		log.debug(f"ElevenLabs: {path} is sent whole, as its format can't be cut")
		return []
	return parts


def _audioFormats(account):
	"""AUDIO_FORMATS from the one that last worked with the API key in use, unless the
	plan has changed since or a better format in the list hasn't been refused yet."""
	keyId = _settings.activeKeyId()
	saved = (_settings.getAccount(keyId, "toolsAudioFormat") if keyId else None) or {}
	if saved.get("format") in AUDIO_FORMATS and account.tier in (None, saved.get("tier")):
		index = AUDIO_FORMATS.index(saved["format"])
		if set(AUDIO_FORMATS[:index]) <= set(saved.get("refused") or ()):
			return AUDIO_FORMATS[index:]
	return AUDIO_FORMATS


def _requestAudio(account, request):
	"""Calls request(outputFormat), which returns the audio, with the best format the plan
	allows, and returns (audio, outputFormat). Runs in a job's thread."""
	from synthDrivers.elevenlabs import _isOutputFormatRejection

	formats = _audioFormats(account)
	for index, outputFormat in enumerate(formats):
		try:
			audio = request(outputFormat)
		except _api.ApiError as e:
			# 403 if the plan doesn't allow it, 400 or 422 if the endpoint doesn't take it.
			if e.status in (400, 403, 422) and _isOutputFormatRejection(e.detail or "") and index + 1 < len(formats):
				log.debug(f"ElevenLabs: {outputFormat} was refused; trying {formats[index + 1]} instead.")
				continue
			raise
		keyId = _settings.activeKeyId()
		# Every better format has been refused by now, in this job or before it.
		refused = list(AUDIO_FORMATS[:AUDIO_FORMATS.index(outputFormat)])
		remembered = {"format": outputFormat, "tier": account.tier, "refused": refused}
		if keyId and _settings.getAccount(keyId, "toolsAudioFormat") != remembered:
			with _settings.editingAccount(keyId) as settings:
				settings["toolsAudioFormat"] = remembered
		return audio, outputFormat


def _wavParts(data):
	"""(fmt chunk, samples) of a WAV file. The data chunk's size is only trusted if it
	fits, as audio made while it was streamed may not know it."""
	if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
		raise ValueError("ElevenLabs sent audio that is not a WAV file")
	fmt = None
	position = 12
	while position + 8 <= len(data):
		chunkId = data[position:position + 4]
		size = struct.unpack("<I", data[position + 4:position + 8])[0]
		start = position + 8
		if chunkId == b"data":
			end = start + size if 0 < size <= len(data) - start else len(data)
			if fmt is None:
				break
			return fmt, data[start:end]
		if chunkId == b"fmt ":
			fmt = data[start:start + size]
		position = start + size + (size & 1)
	raise ValueError("ElevenLabs sent a WAV file without audio")


def _joinWav(files):
	"""WAV files in the same format as one WAV file, with its sizes right."""
	fmt = None
	samples = []
	for data in files:
		partFmt, partSamples = _wavParts(data)
		fmt = fmt or partFmt
		samples.append(partSamples)
	pcm = b"".join(samples)
	return b"".join((
		b"RIFF", struct.pack("<I", 4 + 8 + len(fmt) + 8 + len(pcm)), b"WAVE",
		b"fmt ", struct.pack("<I", len(fmt)), fmt,
		b"data", struct.pack("<I", len(pcm)), pcm,
	))


def _saveTemp(audio, extension):
	path = _tempPath(extension)
	with open(path, "wb") as file:
		file.write(audio)
	return path


def _audioResult(parts, outputFormat):
	"""A temporary file with the audio parts got in outputFormat, joined. MP3 parts can
	simply follow each other; WAV parts get one header."""
	extension = outputFormat.split("_")[0]
	return _saveTemp(_joinWav(parts) if extension == "wav" else b"".join(parts), extension)


def _speakerNumber(speakerId):
	"""1 for ElevenLabs' speaker_0, and so on; None for an id in another form."""
	match = re.fullmatch(r"speaker_(\d+)", speakerId or "")
	return int(match.group(1)) + 1 if match else None


def _speakerLabel(speakerId, names):
	if names.get(speakerId):
		return names[speakerId]
	number = _speakerNumber(speakerId)
	if number is None:
		return speakerId
	# Translators: names a speaker in a transcript, e.g. "Speaker 2".
	return _("Speaker {number}").format(number=number)


def _transcriptText(result, speakers):
	"""The transcript's text; with speakers, a line for each speaker in turn."""
	words = result.get("words") or []
	if not speakers or not any(word.get("speaker_id") for word in words):
		return (result.get("text") or "").strip()
	# Only there if ElevenLabs was asked to find them.
	names = result.get("speaker_names") or {}
	lines = []
	speaker = None
	text = ""
	for word in words:
		# Spaces come as words of their own, which don't start a speaker's turn.
		if word.get("type") != "spacing" and word.get("speaker_id") not in (None, speaker):
			if text.strip():
				lines.append(f"{_speakerLabel(speaker, names)}: {text.strip()}")
			speaker = word["speaker_id"]
			text = ""
		text += word.get("text", "")
	if text.strip():
		lines.append(f"{_speakerLabel(speaker, names)}: {text.strip()}")
	return "\n".join(lines)


def _srtTime(seconds):
	milliseconds = int(round(seconds * 1000))
	hours, milliseconds = divmod(milliseconds, 3600000)
	minutes, milliseconds = divmod(milliseconds, 60000)
	seconds, milliseconds = divmod(milliseconds, 1000)
	return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def _subtitles(words):
	"""The timed words as subtitles in SRT format; None if they have no times."""
	# Each cue is [start, end, text, speaker].
	cues = []
	cue = None
	for word in words:
		text = word.get("text", "")
		if word.get("type") == "spacing":
			if cue is not None:
				cue[2] += " "
			continue
		start, end = word.get("start"), word.get("end")
		if start is None or end is None:
			continue
		if cue is not None and (
			end - cue[0] > SUBTITLE_MAX_SECONDS
			or len(cue[2].strip()) + len(text) > SUBTITLE_MAX_CHARS
			or start - cue[1] > SUBTITLE_PAUSE_SECONDS
			or word.get("speaker_id") != cue[3]
		):
			cue = None
		if cue is None:
			cue = [start, end, "", word.get("speaker_id")]
			cues.append(cue)
		cue[1] = end
		cue[2] += text
		if text.rstrip().endswith((".", "?", "!")) and cue[1] - cue[0] >= SUBTITLE_MIN_SECONDS:
			cue = None
	if not cues:
		return None
	blocks = []
	for index, (start, end, text, speaker) in enumerate(cues, 1):
		lines = textwrap.wrap(" ".join(text.split()), SUBTITLE_LINE_CHARS)
		blocks.append(f"{index}\n{_srtTime(start)} --> {_srtTime(end)}\n" + "\n".join(lines))
	return "\n\n".join(blocks) + "\n"


class _Job:
	"""One file, link or text for a tool. run(key, cancel, report) returns the result's data,
	status is shown as it starts, label names it to the user, name is what its result is
	saved as, and source is what was sent."""

	def __init__(self, run, status, label="", name="ElevenLabs", source=None):
		self.run = run
		self.status = status
		self.label = label
		self.name = name
		self.source = source


class _Result:
	"""What a _Job made."""

	def __init__(self, job, data):
		self.label = job.label
		self.name = job.name
		self.source = job.source
		self.data = data
		# Until the user has saved it.
		self.unsaved = True


class _ToolTab(wx.ScrolledWindow):
	"""A tool's tab: what to send, a button that sends it, and the jobs that run in the
	background one at a time, with a progress bar and a status line.

	Subclasses add their controls in makeControls: the input, then _addJobControls, then
	the results' controls. They define _prepare, which returns the _Jobs to run, or None,
	_showResult, which shows the chosen result, _resultControl, which gets the focus when
	it's ready, and _saveTo, which saves it in a folder."""

	# Whether the tool sends files or links, for its messages.
	sendsFiles = False

	def __init__(self, parent, account):
		super().__init__(parent, style=wx.VSCROLL | wx.TAB_TRAVERSAL)
		self.SetScrollRate(0, 20)
		self.account = account
		sizer = wx.BoxSizer(wx.VERTICAL)
		self.helper = guiHelper.BoxSizerHelper(self, sizer=sizer)
		# The running jobs' Event, set to stop them; None while none run.
		self._cancel = None
		# The jobs last started, and those of them that aren't done.
		self._jobs = []
		self._left = []
		self._results = []
		self.makeControls()
		jobControls = (self._runButton, self._stopButton, self._progress, self._status)
		self._outputs = [
			control for control in self.GetChildren()
			if control not in self._inputs and control not in jobControls
		]
		outer = wx.BoxSizer(wx.VERTICAL)
		outer.Add(sizer, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(outer)
		self._showResult()
		self._updateControls()

	@property
	def busy(self):
		return self._cancel is not None

	@property
	def unsaved(self):
		"""How many results the user hasn't saved yet."""
		return sum(result.unsaved for result in self._results)

	def _updateControls(self):
		"""Hides what can't be used: the input while jobs run, the results' controls while
		the first result is awaited, and the list of results unless there are several."""
		for control in self._inputs + [self._runButton]:
			control.Show(not self.busy)
		for control in self._outputs:
			control.Show(bool(self._results) or not self.busy)
		for control in self._severalControls:
			control.Show(len(self._results) > 1)
		self.Layout()
		self.FitInside()

	def _addFileBox(self, label):
		"""A box for the files to send, one on each line, with a button that browses for them."""
		self.helper.addItem(wx.StaticText(self, label=label))
		self._source = self.helper.addItem(
			wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_DONTWRAP, size=(550, 60)), flag=wx.EXPAND
		)
		# Translators: button that chooses the files a tool sends to ElevenLabs.
		browseButton = self.helper.addItem(wx.Button(self, label=_("&Browse...")))
		browseButton.Bind(wx.EVT_BUTTON, self._onBrowse)

	def _onBrowse(self, evt):
		current = next(iter(self._sourceLines()), "")
		dialog = wx.FileDialog(
			self,
			# Translators: title of the dialog choosing the files a tool sends to ElevenLabs.
			_("Choose a file"),
			defaultDir=os.path.dirname(current) if os.path.isfile(current) else "",
			# Translators: the file types offered when choosing a file for a tool.
			wildcard=_("Audio and video files") + f"|{MEDIA_EXTENSIONS}|" + _("All files") + "|*.*",
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE,
		)
		try:
			if dialog.ShowModal() == wx.ID_OK:
				self._source.SetValue("\n".join(dialog.GetPaths()))
		finally:
			dialog.Destroy()
		self._source.SetFocus()

	def _sourceLines(self):
		"""The lines of the file box, each once, without the quotes Explorer copies paths with."""
		lines = (line.strip().strip('"') for line in self._source.GetValue().splitlines())
		return list(dict.fromkeys(line for line in lines if line))

	def _sources(self, missing, links=False):
		"""The files, and links if allowed, in the file box. None if one can't be used, once
		the user has been told; missing is the message if there is nothing else to say."""
		sources = self._sourceLines()
		unusable = [source for source in sources if not (os.path.isfile(source) or links and _isLink(source))]
		if sources and not unusable:
			return sources
		if len(sources) > 1:
			# Translators: shown before a list of the lines in the file box that aren't files, or links if allowed.
			missing = "\n".join([_("These can't be used:")] + unusable)
		showError(self, missing)
		self._source.SetFocus()
		return None

	def _addResultList(self):
		"""The list of results, shown once there are several, like _addSaveAll's button."""
		# Translators: label of the list choosing which of several results to play, read or save.
		self._resultList = self.helper.addLabeledControl(_("Res&ults:"), wx.Choice, choices=[])
		self._resultList.Bind(wx.EVT_CHOICE, lambda evt: self._showResult())
		self._severalControls = [self._resultList.GetPrevSibling(), self._resultList]

	def _addSaveAll(self, buttons):
		# Translators: button that saves all of a tool's results in a folder.
		button = buttons.addButton(self, label=_("Sav&e all..."))
		button.Bind(wx.EVT_BUTTON, self._onSaveAll)
		self._severalControls.append(button)

	def _addJobControls(self, runLabel):
		"""The button that starts the jobs, labelled runLabel, and one that stops them."""
		# Every control added so far is for what to send.
		self._inputs = list(self.GetChildren())
		buttons = self.helper.addItem(guiHelper.ButtonHelper(wx.HORIZONTAL))
		self._runButton = buttons.addButton(self, label=runLabel)
		self._runButton.Bind(wx.EVT_BUTTON, self._onRun)
		# Translators: button that stops a tool's job while it runs.
		self._stopButton = buttons.addButton(self, label=_("Sto&p"))
		self._stopButton.Bind(wx.EVT_BUTTON, self._onStop)
		self._stopButton.Disable()
		self._progress = self.helper.addItem(wx.Gauge(self, range=100), flag=wx.EXPAND)
		self._status = self.helper.addItem(wx.StaticText(self, label=""))

	def _setStatus(self, text, speak=True):
		self._status.SetLabel(text)
		self.Layout()
		if speak:
			ui.message(text)

	def _onRun(self, evt):
		if self.busy:
			return
		key = _settings.getApiKey()
		if not key:
			# Translators: shown when a tool is used before an API key has been added.
			showError(self, _("Add an API key in the ElevenLabs TTS category of NVDA's settings first."))
			return
		jobs = self._prepare()
		if jobs is None:
			return
		# Only after several files, as a single result is often tried again on purpose.
		if self.unsaved and len(self._jobs) > 1 and not confirm(
			self,
			# Translators: asked when a tool is started again while results of several files aren't saved.
			_("Some results haven't been saved and will be replaced. Continue?"),
		):
			return
		self._jobs = jobs
		self._left = list(jobs)
		cancel = self._cancel = threading.Event()
		self._progress.SetValue(0)
		self._stopButton.Enable()
		# Moved first, as the button with the focus is hidden next.
		self._stopButton.SetFocus()
		self._updateControls()
		threading.Thread(
			target=self._runJobs,
			args=(jobs, key, cancel),
			name="ElevenLabsTool",
			daemon=True,
		).start()

	def _runJobs(self, jobs, key, cancel):
		"""Runs the jobs one at a time in their own thread, and reports back on the GUI thread."""
		failures = []
		for number, job in enumerate(jobs, 1):
			status = job.status
			if len(jobs) > 1:
				# Translators: shown and spoken as each of several files is started, e.g. "2 of 5: interview.mp3".
				status = _("{number} of {total}: {name}").format(number=number, total=len(jobs), name=job.label)
			wx.CallAfter(self._onProgress, cancel, 0, status)
			# Whether the next jobs would fail in the same way.
			hopeless = False
			try:
				data = job.run(key, cancel, self._reporter(cancel))
			except _api.Cancelled:
				return
			except _api.ApiError as e:
				log.warning(f"ElevenLabs: {type(self).__name__} failed. {e}")
				message = _errorMessage(e, self.sendsFiles)
				hopeless = e.outOfCredits or e.status in (401, 403)
			except _ToolFailed as e:
				log.warning(f"ElevenLabs: {type(self).__name__} failed. {e}")
				message = str(e)
				hopeless = e.outOfCredits
			except Exception:
				log.error(f"ElevenLabs: {type(self).__name__} failed", exc_info=True)
				# Translators: shown when a tool's job fails unexpectedly.
				message = _("The job failed. See the NVDA log for details.")
			else:
				wx.CallAfter(self._onJobDone, cancel, job, data)
				continue
			failures.append((job.label, message))
			if hopeless:
				break
		wx.CallAfter(self._onDone, cancel, failures)

	def _reporter(self, cancel):
		"""The report function for a job, which calls report(percent) or report(percent, status)
		as it goes."""
		last = None

		def report(percent, status=None):
			nonlocal last
			# Only whole percents, so the GUI isn't flooded.
			if percent != last or status:
				last = percent
				wx.CallAfter(self._onProgress, cancel, percent, status)

		return report

	@staticmethod
	def uploadProgress(report):
		"""A progress function for _api that reports the upload, then waiting for the answer."""
		def progress(sent, total):
			percent = sent * 100 // total if total else 100
			if percent < 100:
				report(percent)
			else:
				# Translators: shown and spoken once everything is sent, while ElevenLabs works on it.
				report(100, _("Waiting for ElevenLabs..."))
		return progress

	def _isCurrent(self, cancel):
		"""Whether the jobs with the Event cancel still run, in a tab that's still open."""
		return bool(self) and cancel is self._cancel and not cancel.is_set()

	def _onProgress(self, cancel, percent, status):
		if not self._isCurrent(cancel):
			return
		self._progress.SetValue(percent)
		if status:
			self._setStatus(status)

	def _endJobs(self):
		self._cancel = None
		self._stopButton.Disable()
		self._progress.SetValue(0)
		if 0 < len(self._left) < len(self._jobs):
			# So trying again doesn't pay for those that are done.
			self._setSources([job.source for job in self._left])
		self._updateControls()

	def _setSources(self, sources):
		"""Puts sources, from _Jobs, back as what to send."""
		self._source.SetValue("\n".join(sources))

	def _onJobDone(self, cancel, job, data):
		if not self._isCurrent(cancel):
			self._discard(data)
			return
		if len(self._left) == len(self._jobs):
			# The old results are kept until there is a new one.
			self._clearResults()
		self._left.remove(job)
		self._results.append(_Result(job, data))
		self._resultList.Append(job.label)
		if len(self._results) == 1:
			self._resultList.SetSelection(0)
			self._showResult()
		self._updateControls()

	def _onDone(self, cancel, failures):
		"""Called once no more jobs run, with (label, message) for each that failed."""
		if not self._isCurrent(cancel):
			return
		total = len(self._jobs)
		done = total - len(self._left)
		self._endJobs()
		if failures:
			status = failures[0][1]
			details = []
			if total > 1:
				# Translators: shown when some of several files failed or weren't tried; the reasons follow.
				status = _("Done: {done} of {total}. The rest are still listed, so you can try them again.")
				status = status.format(done=done, total=total)
				details = [f"{label}: {message}" for label, message in failures]
			self._setStatus(status, speak=False)
			showError(self, "\n".join([status] + details))
			# NVDA may have exited meanwhile.
			if not self:
				return
		else:
			self._setStatus(self._doneMessage())
		if wx.Window.FindFocus() in self._outputs or not self.IsShown():
			# The user is already at the results, or on another tab.
			return
		if not done:
			self._runButton.SetFocus()
		elif len(self._results) > 1:
			self._resultList.SetFocus()
		else:
			self._resultControl().SetFocus()

	def _doneMessage(self):
		# Translators: shown and spoken when a tool's jobs have finished.
		return _("Done.")

	@property
	def _result(self):
		"""The chosen result, or None if there is none."""
		index = self._resultList.GetSelection()
		return self._results[index] if 0 <= index < len(self._results) else None

	def _clearResults(self):
		for result in self._results:
			self._discard(result.data)
		self._results = []
		self._resultList.Clear()
		self._showResult()

	def _discard(self, data):
		"""Removes what a result's data keeps outside memory."""

	def _onStop(self, evt):
		self.stop()
		self._runButton.SetFocus()

	def stop(self):
		"""Stops the running jobs, if any. An answer that still comes is ignored."""
		if self._cancel is None:
			return
		self._cancel.set()
		self._endJobs()
		# Translators: shown and spoken when a tool's job is stopped.
		self._setStatus(_("Stopped."))

	def _onSaveAll(self, evt):
		# Translators: title of the dialog choosing the folder to save all results in.
		dialog = wx.DirDialog(self, _("Choose a folder for the results"))
		try:
			if dialog.ShowModal() != wx.ID_OK:
				return
			folder = dialog.GetPath()
		finally:
			dialog.Destroy()
		for result in self._results:
			try:
				self._saveTo(result, folder)
			except OSError:
				self._saveFailed(os.path.join(folder, result.name))
				return
			result.unsaved = False
		ui.message(_("Saved"))

	def _saved(self):
		self._result.unsaved = False
		# Translators: spoken when a tool's result has been saved.
		ui.message(_("Saved"))

	def _saveFailed(self, path):
		log.error(f"ElevenLabs: could not save {path}", exc_info=True)
		# Translators: shown when a tool's result can't be saved.
		showError(self, _("The file could not be saved. See the NVDA log for details."))

	def terminate(self):
		self.stop()
		self._clearResults()


class _SpeechToTextTab(_ToolTab):
	"""Transcribes audio or video files, or links to them, with ElevenLabs speech to text.
	A result's data is (ElevenLabs' answer, the transcript's text)."""

	# Translators: the tab in the ElevenLabs Tools dialog that transcribes audio and video.
	title = _("Speech to text")
	sendsFiles = True

	def makeControls(self):
		saved = _settings.get("speechToText") or {}
		helper = self.helper
		# Translators: label of the box for the files or links to transcribe or dub.
		self._addFileBox(_("Audio or video &files, or links to them, one per line:"))
		self._modelIds = [modelId for modelId, name in SPEECH_TO_TEXT_MODELS]
		self._modelList = helper.addLabeledControl(
			# Translators: label of the box choosing a tool's model.
			_("&Model:"),
			wx.Choice,
			choices=[name for modelId, name in SPEECH_TO_TEXT_MODELS],
		)
		model = saved.get("model")
		self._modelList.SetSelection(self._modelIds.index(model) if model in self._modelIds else 0)
		self._modelList.Bind(wx.EVT_CHOICE, lambda evt: self._enableOptions())
		languages = _languages()
		self._languageIds = [langId for langId, name in languages]
		self._languageList = helper.addLabeledControl(
			# Translators: label of the box choosing the language spoken in the file to transcribe.
			_("&Language:"),
			wx.Choice,
			choices=[name for langId, name in languages],
		)
		language = saved.get("language")
		self._languageList.SetSelection(self._languageIds.index(language) if language in self._languageIds else 0)
		# Translators: checkbox that puts each speaker's turn on a line of its own in the transcript.
		self._speakersCheck = helper.addItem(wx.CheckBox(self, label=_("Mark spea&kers")))
		self._speakersCheck.SetValue(bool(saved.get("speakers", False)))
		self._speakersCheck.Bind(wx.EVT_CHECKBOX, lambda evt: self._enableOptions())
		self._speakerCount = helper.addLabeledControl(
			# Translators: label of the box for the most speakers there can be in a file to transcribe.
			_("Number &of speakers, 0 for automatic:"),
			wx.SpinCtrl,
			min=0,
			max=SPEECH_TO_TEXT_MAX_SPEAKERS,
			initial=int(saved.get("speakerCount") or 0),
		)
		# Translators: checkbox that names speakers in the transcript by what they're called in the recording.
		self._namesCheck = helper.addItem(wx.CheckBox(self, label=_("Use the speakers' &names if they're said")))
		self._namesCheck.SetValue(bool(saved.get("speakerNames", False)))
		# Translators: checkbox that marks sounds such as laughter in the transcript.
		self._eventsCheck = helper.addItem(wx.CheckBox(self, label=_("Mark sounds such as laug&hter")))
		self._eventsCheck.SetValue(bool(saved.get("events", True)))
		# Translators: checkbox that leaves filler words such as "um" out of the transcript.
		self._noVerbatimCheck = helper.addItem(wx.CheckBox(self, label=_("Leave out filler &words")))
		self._noVerbatimCheck.SetValue(bool(saved.get("noVerbatim", False)))
		self._numberFormats = [numberFormat for numberFormat, name in NUMBER_FORMATS]
		self._numbersList = helper.addLabeledControl(
			# Translators: label of the box choosing how numbers are written in a transcript.
			_("Write numbers &as:"),
			wx.Choice,
			choices=[name for numberFormat, name in NUMBER_FORMATS],
		)
		numbers = saved.get("numbers")
		self._numbersList.SetSelection(self._numberFormats.index(numbers) if numbers in self._numberFormats else 0)
		# Translators: label of the box for names and terms ElevenLabs should recognize in a recording.
		self._termsBox = helper.addLabeledControl(_("Words to l&isten for, separated by commas:"), wx.TextCtrl)
		self._termsBox.SetValue(saved.get("terms") or "")
		# Translators: button that sends the file or link to ElevenLabs to be transcribed.
		self._addJobControls(_("&Transcribe"))
		self._addResultList()
		# Translators: label of the box showing the transcript.
		helper.addItem(wx.StaticText(self, label=_("T&ranscript:")))
		self._transcript = helper.addItem(
			wx.TextCtrl(self, style=wx.TE_MULTILINE | wx.TE_READONLY, size=(550, 200)),
			proportion=1,
			flag=wx.EXPAND,
		)
		buttons = helper.addItem(guiHelper.ButtonHelper(wx.HORIZONTAL))
		# Translators: button that saves a tool's result as a file.
		self._saveButton = buttons.addButton(self, label=_("&Save as..."))
		self._saveButton.Bind(wx.EVT_BUTTON, self._onSave)
		# Translators: button that copies the transcript to the clipboard.
		self._copyButton = buttons.addButton(self, label=_("Cop&y"))
		self._copyButton.Bind(wx.EVT_BUTTON, self._onCopy)
		self._addSaveAll(buttons)
		self._enableOptions()

	def _enableOptions(self):
		"""Enables the settings that can be used with the chosen model and speakers."""
		speakers = self._speakersCheck.GetValue()
		self._speakerCount.Enable(speakers)
		self._namesCheck.Enable(speakers)
		self._numbersList.Enable(self._modelIds[self._modelList.GetSelection()] == "scribe_v3")

	def _prepare(self):
		# Translators: shown when Transcribe is pressed without a file or link that can be used.
		sources = self._sources(_("Choose an audio or video file, or enter a link to one."), links=True)
		if sources is None:
			return None
		options = {
			"model": self._modelIds[self._modelList.GetSelection()],
			"language": self._languageIds[self._languageList.GetSelection()],
			"speakers": self._speakersCheck.GetValue(),
			"events": self._eventsCheck.GetValue(),
			"noVerbatim": self._noVerbatimCheck.GetValue(),
			"speakerCount": self._speakerCount.GetValue(),
			"speakerNames": self._namesCheck.GetValue(),
			"numbers": self._numberFormats[self._numbersList.GetSelection()],
			"terms": self._termsBox.GetValue().strip(),
		}
		# Remembered for next time.
		with _settings.editing() as settings:
			settings["speechToText"] = options
		fields = [
			("model_id", options["model"]),
			("diarize", options["speakers"]),
			("tag_audio_events", options["events"]),
			# Word times make the subtitles.
			("timestamps_granularity", "word"),
		]
		if options["language"] != "auto":
			fields.append(("language_code", options["language"]))
		if options["noVerbatim"]:
			# Only sent when checked, in case a model doesn't take it.
			fields.append(("no_verbatim", True))
		if options["speakers"]:
			if options["speakerCount"]:
				fields.append(("num_speakers", options["speakerCount"]))
			if options["speakerNames"]:
				fields.append(("infer_speaker_names", True))
		if options["numbers"] and options["model"] == "scribe_v3":
			fields.append(("numbers_format", options["numbers"]))
		fields.extend(("keyterms", term) for term in _terms(options["terms"]))
		return [self._job(source, fields, options["speakers"]) for source in sources]

	def _job(self, source, fields, speakers):
		isLink = _isLink(source)

		def run(key, cancel, report):
			result = _api.postForm(
				"/v1/speech-to-text",
				key,
				cancel,
				fields + ([("source_url", source)] if isLink else []),
				[] if isLink else [("file", source)],
				self.uploadProgress(report),
			)
			return result, _transcriptText(result, speakers)

		return _Job(
			run,
			# Translators: shown and spoken while a link is sent to ElevenLabs.
			_("Sending the link to ElevenLabs...") if isLink
			# Translators: shown and spoken while a file is sent to ElevenLabs.
			else _("Sending the file to ElevenLabs..."),
			label=source if isLink else os.path.basename(source),
			name=_sourceName(source),
			source=source,
		)

	def _showResult(self):
		text = self._result.data[1] if self._result else ""
		self._transcript.SetValue(text)
		self._transcript.SetInsertionPoint(0)
		for button in (self._saveButton, self._copyButton):
			button.Enable(bool(text))

	def _doneMessage(self):
		if len(self._results) == 1 and not self._result.data[1]:
			# Translators: shown and spoken when ElevenLabs heard no speech.
			return _("ElevenLabs found no speech.")
		return super()._doneMessage()

	def _resultControl(self):
		return self._transcript if self._result.data[1] else self._runButton

	def _saveTo(self, result, folder):
		answer, text = result.data
		if not text:
			return
		subtitles = _subtitles(answer.get("words") or [])
		path = os.path.join(folder, _freeName(folder, result.name, ("txt", "srt")))
		_writeText(f"{path}.txt", text + "\n")
		if subtitles is not None:
			_writeText(f"{path}.srt", subtitles)

	def _onSave(self, evt):
		result = self._result
		isLink = _isLink(result.source)
		dialog = wx.FileDialog(
			self,
			# Translators: title of the dialog saving the transcript.
			_("Save transcript"),
			defaultDir="" if isLink else os.path.dirname(result.source),
			defaultFile="" if isLink else result.name,
			# Translators: the file types a transcript can be saved as.
			wildcard=_("Text") + " (*.txt)|*.txt|" + _("Subtitles") + " (*.srt)|*.srt",
			style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		)
		try:
			if dialog.ShowModal() != wx.ID_OK:
				return
			path = dialog.GetPath()
			subtitles = dialog.GetFilterIndex() == 1 or path.lower().endswith(".srt")
		finally:
			dialog.Destroy()
		if subtitles:
			content = _subtitles(result.data[0].get("words") or [])
			if content is None:
				# Translators: shown when a transcript has no times to make subtitles from.
				showError(self, _("This transcript has no times, so it can't be saved as subtitles."))
				return
		else:
			content = self._transcript.GetValue() + "\n"
		try:
			_writeText(path, content)
		except OSError:
			self._saveFailed(path)
			return
		self._saved()

	def _onCopy(self, evt):
		if api.copyToClip(self._transcript.GetValue()):
			self._result.unsaved = False
			# Translators: spoken when the transcript has been copied to the clipboard.
			ui.message(_("Transcript copied"))


class _AudioToolTab(_ToolTab):
	"""A tool whose jobs return audio, which can be played and saved. A result's data is
	(path of the audio, path of its subtitles or None), both temporary files."""

	def _addAudioResult(self):
		self._addResultList()
		buttons = self.helper.addItem(guiHelper.ButtonHelper(wx.HORIZONTAL))
		# Translators: button that plays a tool's audio, or stops it while it plays.
		self._playButton = buttons.addButton(self, label=_("Pla&y"))
		self._playButton.Bind(wx.EVT_BUTTON, self._onPlay)
		self._saveButton = buttons.addButton(self, label=_("&Save as..."))
		self._saveButton.Bind(wx.EVT_BUTTON, self._onSave)
		self._addSaveAll(buttons)

	def _showResult(self):
		for button in (self._playButton, self._saveButton):
			button.Enable(self._result is not None)

	def _resultControl(self):
		return self._playButton

	def _discard(self, data):
		for path in data:
			if path is None:
				continue
			if _player.path == path:
				_player.stop()
			try:
				os.remove(path)
			except OSError:
				log.debugWarning(f"ElevenLabs: could not remove {path}", exc_info=True)

	def _saveTo(self, result, folder):
		files = [(path, os.path.splitext(path)[1].lstrip(".")) for path in result.data if path]
		name = _freeName(folder, result.name, [extension for path, extension in files])
		for path, extension in files:
			shutil.copyfile(path, os.path.join(folder, f"{name}.{extension}"))

	def _onPlay(self, evt):
		path = self._result.data[0]
		if _player.isPlaying(path):
			_player.stop()
			return
		try:
			_player.play(path)
			return
		except OSError:
			# MCI doesn't play every format, e.g. FLAC on some versions of Windows.
			log.debugWarning("ElevenLabs: MCI could not play the audio", exc_info=True)
		try:
			# The default player, outside NVDA, which Play can't stop.
			os.startfile(path)
		except OSError:
			log.error("ElevenLabs: could not play the audio", exc_info=True)
			# Translators: shown when a tool's audio can't be played.
			showError(self, _("The audio could not be played. See the NVDA log for details."))

	def _onSave(self, evt):
		audioPath = self._result.data[0]
		extension = os.path.splitext(audioPath)[1].lstrip(".")
		dialog = wx.FileDialog(
			self,
			# Translators: title of the dialog saving a tool's audio.
			_("Save audio"),
			defaultFile=f"{self._result.name}.{extension}",
			wildcard=f"{extension.upper()} (*.{extension})|*.{extension}",
			style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		)
		try:
			if dialog.ShowModal() != wx.ID_OK:
				return
			path = dialog.GetPath()
		finally:
			dialog.Destroy()
		try:
			shutil.copyfile(audioPath, path)
		except OSError:
			self._saveFailed(path)
			return
		self._saved()

	def _onRun(self, evt):
		# An old result stops playing while new ones are made.
		if not self.busy and any(_player.path == result.data[0] for result in self._results):
			_player.stop()
		super()._onRun(evt)


class _VoiceChoice:
	"""A box choosing one of the account's voices, filled once they are read."""

	def __init__(self, tab, label):
		self.box = tab.helper.addLabeledControl(label, wx.Choice, choices=[])
		self.box.Disable()
		self._ids = []

	def fill(self, voices, selected):
		self._ids = [voice["id"] for voice in voices]
		self.box.SetItems([voice["name"] for voice in voices])
		if self._ids:
			self.box.SetSelection(self._ids.index(selected) if selected in self._ids else 0)
		self.box.Enable(bool(self._ids))

	@property
	def selected(self):
		index = self.box.GetSelection()
		return self._ids[index] if 0 <= index < len(self._ids) else None


class _VoiceSettings:
	"""How a voice sounds: a checkbox for its own settings on ElevenLabs' website, and
	controls for choosing others, named as in the voice_settings they're sent in. Only
	those in offered, which some of the tool's models take, are shown."""

	def __init__(self, tab, saved, offered):
		from synthDrivers import elevenlabs as driver

		helper = tab.helper
		# Translators: checkbox for using a voice with the settings it has on the ElevenLabs website.
		self._ownCheck = helper.addItem(wx.CheckBox(tab, label=_("Use the voice's own settin&gs")))
		self._ownCheck.SetValue(bool(saved.get("own", True)))
		self._ownCheck.Bind(wx.EVT_CHECKBOX, lambda evt: self.enable(self._taken))
		slowest, fastest = (round(speed * 100) for speed in driver.API_SPEED_RANGE)
		self._controls = {}
		for name, label, least, most, default in (
			("stability", _("Stability"), 0, 100, driver.DEFAULT_STABILITY),
			("similarity_boost", _("Clarity"), 0, 100, driver.DEFAULT_CLARITY),
			("style", _("Style"), 0, 100, driver.DEFAULT_STYLE),
			# Translators: label of the box for a voice's speed, where 100 is normal.
			("speed", _("Speed in percent"), slowest, fastest, 100),
		):
			if name in offered:
				self._controls[name] = helper.addLabeledControl(
					f"{label}:", wx.SpinCtrl, min=least, max=most, initial=int(saved.get(name, default))
				)
		boost = self._controls["use_speaker_boost"] = helper.addItem(wx.CheckBox(tab, label=_("Speaker boost")))
		boost.SetValue(bool(saved.get("use_speaker_boost", driver.DEFAULT_SPEAKER_BOOST)))
		self.enable(())

	def enable(self, taken):
		"""Enables the settings in taken, the names of those that the chosen model takes."""
		self._taken = taken
		self._ownCheck.Enable(any(name in taken for name in self._controls))
		for name, control in self._controls.items():
			control.Enable(name in taken and not self._ownCheck.GetValue())

	def options(self):
		"""What to remember for next time."""
		return {"own": self._ownCheck.GetValue(), **{n: c.GetValue() for n, c in self._controls.items()}}

	def values(self, model):
		"""The voice_settings to send to model, or None for the voice's own."""
		from synthDrivers.elevenlabs import PRESET_STABILITY_MODELS, STABILITY_PRESETS

		values = {
			name: value if isinstance(value, bool) else value / 100
			for name, value in ((name, control.GetValue()) for name, control in self._controls.items())
			if name in self._taken
		}
		if self._ownCheck.GetValue() or not values:
			return None
		if model in PRESET_STABILITY_MODELS and "stability" in values:
			values["stability"] = min(STABILITY_PRESETS, key=lambda preset: abs(preset - values["stability"]))
		return values


class _TextToAudioTab(_AudioToolTab):
	"""Reads texts with an ElevenLabs voice into audio files. Voice tags switch voice as in
	the synthesizer, and a long text is sent in parts."""

	# Translators: the tab in the ElevenLabs Tools dialog that reads a text into an audio file.
	title = _("Text to audio")

	def makeControls(self):
		from synthDrivers.elevenlabs import NORMALIZATIONS

		helper = self.helper
		# The texts as [name, text]; several once several text files are opened.
		self._texts = [["ElevenLabs", ""]]
		self._textIndex = 0
		# Translators: label of the list choosing which of several opened text files to show.
		self._textList = helper.addLabeledControl(_("Text f&ile:"), wx.Choice, choices=[])
		self._textList.Bind(wx.EVT_CHOICE, self._onText)
		# Translators: label of the box for the text to read into an audio file.
		helper.addItem(wx.StaticText(self, label=_("&Text:")))
		self._text = helper.addItem(
			wx.TextCtrl(self, style=wx.TE_MULTILINE, size=(550, 150)),
			proportion=1,
			flag=wx.EXPAND,
		)
		self._text.Bind(wx.EVT_TEXT, lambda evt: self._showCount())
		self._count = helper.addItem(wx.StaticText(self, label=""))
		# Translators: button that puts the text of one or more text files in the box.
		openButton = helper.addItem(wx.Button(self, label=_("&Open text file...")))
		openButton.Bind(wx.EVT_BUTTON, self._onOpen)
		# Translators: label of the box choosing a tool's voice.
		self._voice = _VoiceChoice(self, _("&Voice:"))
		self._modelIds = []
		self._modelList = helper.addLabeledControl(_("&Model:"), wx.Choice, choices=[])
		self._modelList.Disable()
		self._modelList.Bind(wx.EVT_CHOICE, lambda evt: self._enableOptions())
		saved = _settings.get("textToAudio") or {}
		languages = _languages()
		self._languageIds = [langId for langId, name in languages]
		self._languageList = helper.addLabeledControl(
			_("&Language:"), wx.Choice, choices=[name for langId, name in languages]
		)
		language = saved.get("language")
		self._languageList.SetSelection(self._languageIds.index(language) if language in self._languageIds else 0)
		self._normalizations = list(NORMALIZATIONS)
		self._normalizationList = helper.addLabeledControl(
			_("Text normalization") + ":", wx.Choice, choices=list(NORMALIZATIONS.values())
		)
		normalization = saved.get("normalization")
		self._normalizationList.SetSelection(
			self._normalizations.index(normalization) if normalization in self._normalizations else 0
		)
		self._voiceSettings = _VoiceSettings(
			self, saved.get("voiceSettings") or {}, VOICE_CHANGER_V1_SETTINGS + ("speed",)
		)
		# Translators: button that reads the text into an audio file with ElevenLabs.
		self._addJobControls(_("Create &audio"))
		self._addAudioResult()
		self._showCount()
		self._enableOptions()
		self._runButton.Disable()
		# Translators: shown while a tool reads the account's voices.
		self._setStatus(_("Loading voices..."), speak=False)
		self.account.whenLoaded(self._onAccount)

	def _onAccount(self, account):
		if not self:
			return
		if account.error:
			self._setStatus(account.error, speak=False)
			return
		saved = _settings.get("textToAudio") or {}
		self._voice.fill(account.shownVoices(), saved.get("voice") or _synthSetting("voice"))
		models = account.modelsFor("can_do_text_to_speech")
		if not models:
			from synthDrivers.elevenlabs import MODELS

			models = [(modelId, info.name) for modelId, info in MODELS.items()]
		self._modelIds = [modelId for modelId, name in models]
		self._modelList.SetItems([name for modelId, name in models])
		model = saved.get("model") or _synthSetting("model")
		self._modelList.SetSelection(self._modelIds.index(model) if model in self._modelIds else 0)
		self._modelList.Enable()
		self._enableOptions()
		self._runButton.Enable()
		self._setStatus("", speak=False)

	def _model(self):
		selection = self._modelList.GetSelection()
		return self._modelIds[selection] if 0 <= selection < len(self._modelIds) else None

	def _enableOptions(self):
		"""Enables the settings the chosen model takes."""
		from synthDrivers.elevenlabs import _modelInfo

		model = self._model()
		taken = _modelInfo(model).settings if model else ()
		self._languageList.Enable(bool(model) and _modelInfo(model).languageCode)
		self._normalizationList.Enable("apply_text_normalization" in taken)
		self._voiceSettings.enable(taken)

	def _updateControls(self):
		super()._updateControls()
		for control in (self._textList.GetPrevSibling(), self._textList):
			control.Show(len(self._texts) > 1 and not self.busy)
		self.Layout()

	def _setSources(self, sources):
		self._texts = [list(source) for source in sources]
		self._textIndex = 0
		self._textList.SetItems([name for name, text in self._texts])
		self._textList.SetSelection(0)
		self._text.SetValue(self._texts[0][1])
		self._updateControls()

	def _keepText(self):
		"""Keeps what was changed in the text shown."""
		self._texts[self._textIndex][1] = self._text.GetValue()

	def _onText(self, evt):
		self._keepText()
		self._textIndex = self._textList.GetSelection()
		self._text.SetValue(self._texts[self._textIndex][1])

	@staticmethod
	def _withoutTags(text):
		from synthDrivers.elevenlabs import _VOICE_TAG

		return _VOICE_TAG.sub(" ", text).strip()

	def _showCount(self):
		# Credits are counted by the characters read, so the count follows every change.
		shown = self._text.GetValue()
		count = sum(
			len(self._withoutTags(shown if index == self._textIndex else text))
			for index, (name, text) in enumerate(self._texts)
		)
		# Translators: how many characters the text to read has, e.g. "Characters: 1200".
		self._count.SetLabel(_("Characters: {count}").format(count=count))

	def _onOpen(self, evt):
		dialog = wx.FileDialog(
			self,
			# Translators: title of the dialog choosing a text file to read into an audio file.
			_("Open text file"),
			# Translators: the file types offered when opening a text file.
			wildcard=_("Text files") + " (*.txt)|*.txt|" + _("All files") + "|*.*",
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE,
		)
		try:
			if dialog.ShowModal() != wx.ID_OK:
				return
			paths = dialog.GetPaths()
		finally:
			dialog.Destroy()
		texts = []
		for path in paths:
			try:
				with open(path, "rb") as file:
					data = file.read()
			except OSError:
				log.error(f"ElevenLabs: could not read {path}", exc_info=True)
				# Translators: shown when a text file can't be read.
				showError(self, _("The text file could not be read. See the NVDA log for details."))
				return
			try:
				text = data.decode("utf-8-sig")
			except UnicodeDecodeError:
				# Not UTF-8, so most likely the Windows code page.
				text = data.decode("mbcs", "replace")
			texts.append((_sourceName(path), text))
		self._setSources(texts)
		(self._textList if len(texts) > 1 else self._text).SetFocus()

	def _segments(self, text, chosen):
		"""text split at its voice tags into (voice id, text), without the tags."""
		from synthDrivers.elevenlabs import _VOICE_TAG, _isRandomTag

		segments = []
		voice = chosen
		start = 0
		for match in [*_VOICE_TAG.finditer(text), None]:
			end = match.start() if match else len(text)
			piece = text[start:end].strip()
			if piece and segments and segments[-1][0] == voice:
				segments[-1] = (voice, f"{segments[-1][1]} {piece}")
			elif piece:
				segments.append((voice, piece))
			if match:
				name = match.group("name")
				if _isRandomTag(match):
					voice = self.account.randomVoice(voice)
				else:
					# An empty name is the chosen voice again.
					voice = self.account.findVoice(name, voice) if name else chosen
				start = match.end()
		return segments

	def _prepare(self):
		self._keepText()
		texts = [(name, text) for name, text in self._texts if self._withoutTags(text)]
		if not texts:
			# Translators: shown when Create audio is pressed without any text.
			showError(self, _("Enter the text to read first."))
			self._text.SetFocus()
			return None
		voice = self._voice.selected
		model = self._model()
		language = self._languageIds[self._languageList.GetSelection()]
		normalization = self._normalizations[self._normalizationList.GetSelection()]
		with _settings.editing() as settings:
			settings["textToAudio"] = {
				"voice": voice,
				"model": model,
				"language": language,
				"normalization": normalization,
				"voiceSettings": self._voiceSettings.options(),
			}
		# Only what differs from the defaults, and only what the model takes.
		options = {"model_id": model}
		if language != "auto" and self._languageList.IsEnabled():
			options["language_code"] = language
		if normalization != "auto" and self._normalizationList.IsEnabled():
			options["apply_text_normalization"] = normalization
		voiceSettings = self._voiceSettings.values(model)
		if voiceSettings:
			options["voice_settings"] = voiceSettings
		return [self._job(name, text, voice, options) for name, text in texts]

	def _job(self, name, text, voice, options):
		limit = self.account.partLimit(options["model_id"])
		# (voice, text, text before, text after); the text around is the same voice's.
		requests = []
		for segmentVoice, segment in self._segments(text, voice):
			parts = _textParts(segment, limit)
			for index, part in enumerate(parts):
				before = " ".join(parts[:index])[-TEXT_CONTEXT_CHARS:]
				after = " ".join(parts[index + 1:])[:TEXT_CONTEXT_CHARS]
				requests.append((segmentVoice, part, before, after))
		total = sum(len(part) for voice, part, before, after in requests)

		def run(key, cancel, report):
			parts = []
			# Settled by the first part, so every part is in the same format.
			outputFormat = None
			done = 0
			for number, (requestVoice, part, before, after) in enumerate(requests, 1):
				if len(requests) > 1:
					report(
						done * 100 // total,
						# Translators: shown and spoken while a long text is read in parts, e.g. "Part 2 of 5...".
						_("Part {part} of {parts}...").format(part=number, parts=len(requests)),
					)
				payload = {"text": part, **options}
				if before:
					payload["previous_text"] = before
				if after:
					payload["next_text"] = after
				path = f"/v1/text-to-speech/{requestVoice}"

				def request(outputFormat):
					return _api.postJsonForAudio(f"{path}?output_format={outputFormat}", key, cancel, payload)[0]

				if outputFormat is None:
					data, outputFormat = _requestAudio(self.account, request)
				else:
					data = request(outputFormat)
				parts.append(data)
				done += len(part)
			return _audioResult(parts, outputFormat), None

		# Translators: shown and spoken while ElevenLabs reads the text into audio.
		return _Job(run, _("Creating audio..."), label=name, name=name, source=(name, text))


class _FileAudioTab(_AudioToolTab):
	"""A tool that sends audio files and gets audio back. Subclasses add their controls
	in makeControls, with _addFileBox first, set fileField, the form field the file is
	sent in, and define _request, which returns the endpoint's path and its form fields.
	With splitsLongFiles, a long WAV or MP3 file is sent in parts and the audio joined."""

	sendsFiles = True
	splitsLongFiles = False

	# Whether the endpoint takes output_format; one that doesn't says what it sends.
	choosesFormat = True

	def _prepare(self):
		# Translators: shown when a tool's button is pressed without a file to send.
		sources = self._sources(_("Choose a file first."))
		if sources is None:
			return None
		path, fields = self._request()
		return [self._job(source, path, fields) for source in sources]

	def _job(self, source, path, fields):
		def send(key, cancel, file, progress, outputFormat=None):
			query = f"?output_format={outputFormat}" if outputFormat else ""
			return _api.postFormForAudio(path + query, key, cancel, fields, [(self.fileField, file)], progress)

		def run(key, cancel, report):
			if not self.choosesFormat:
				audio, contentType = send(key, cancel, source, self.uploadProgress(report))
				extension = AUDIO_EXTENSIONS.get(contentType.split(";")[0].strip().lower(), "mp3")
				return _saveTemp(audio, extension), None
			folder = tempfile.mkdtemp(prefix="elevenlabs-") if self.splitsLongFiles else None
			try:
				parts = (_splitRecording(source, folder) if folder else []) or [source]
				# The format that works is found with the first part and kept for the rest.
				outputFormat = None
				audio = []
				for number, part in enumerate(parts, 1):
					if len(parts) == 1:
						progress = self.uploadProgress(report)
					else:
						done = (number - 1) * 100
						report(done // len(parts), _("Part {part} of {parts}...").format(part=number, parts=len(parts)))

						def progress(sent, total, done=done):
							# Only the percent, as the part is spoken already.
							report((done + (sent * 100 // total if total else 100)) // len(parts))

					def request(outputFormat, part=part, progress=progress):
						return send(key, cancel, part, progress, outputFormat)[0]

					if outputFormat is None:
						data, outputFormat = _requestAudio(self.account, request)
					else:
						data = request(outputFormat)
					audio.append(data)
				return _audioResult(audio, outputFormat), None
			finally:
				if folder:
					shutil.rmtree(folder, ignore_errors=True)

		return _Job(
			run,
			_("Sending the file to ElevenLabs..."),
			label=os.path.basename(source),
			# Named after the file it was made from, without overwriting it.
			name=f"{_sourceName(source)} - ElevenLabs",
			source=source,
		)


class _VoiceChangerTab(_FileAudioTab):
	"""Makes the speech in an audio file sound like another voice, keeping how it was said.
	Voice Changer v2 takes a mode, a pitch shift for singing, and how much of the voice's
	accent, melody and cadence to use for speech; v1 takes voice settings instead."""

	# Translators: the tab in the ElevenLabs Tools dialog that changes the voice in a recording.
	title = _("Voice changer")
	fileField = "audio"
	splitsLongFiles = True

	def makeControls(self):
		helper = self.helper
		# Translators: label of the box for the audio files a tool sends to ElevenLabs.
		self._addFileBox(_("Audio &files, one per line:"))
		self._voice = _VoiceChoice(self, _("&Voice:"))
		self._modelIds = []
		self._modelList = helper.addLabeledControl(_("&Model:"), wx.Choice, choices=[])
		self._modelList.Disable()
		self._modelList.Bind(wx.EVT_CHOICE, lambda evt: self._enableOptions())
		saved = _settings.get("voiceChanger") or {}
		# Translators: checkbox that removes background noise from the recording before its voice is changed.
		self._denoiseCheck = helper.addItem(wx.CheckBox(self, label=_("&Remove background noise")))
		self._denoiseCheck.SetValue(bool(saved.get("removeNoise", False)))
		self._modeList = helper.addLabeledControl(
			# Translators: label of the list of whether Voice Changer v2 changes speech or singing.
			_("Mo&de:"),
			wx.Choice,
			choices=[
				# Translators: the Voice Changer v2 mode for speech.
				_("Speech"),
				# Translators: the Voice Changer v2 mode for singing, which keeps the key.
				_("Singing"),
			],
		)
		self._modeList.SetSelection(1 if saved.get("mode") == "singing" else 0)
		self._modeList.Bind(wx.EVT_CHOICE, lambda evt: self._enableOptions())
		self._pitchSpin = helper.addLabeledControl(
			# Translators: label of how many semitones Voice Changer v2 moves singing up or down.
			_("Pi&tch shift in semitones:"),
			wx.SpinCtrl,
			min=-VOICE_CHANGER_MAX_SEMITONES,
			max=VOICE_CHANGER_MAX_SEMITONES,
			initial=int(saved.get("pitch") or 0),
		)
		accents = [accent for accent, name in VOICE_CHANGER_ACCENTS]
		self._accentList = helper.addLabeledControl(
			# Translators: label of the list of accents Voice Changer v2 can give the voice.
			_("&Accent:"),
			wx.Choice,
			# Translators: the accent choice that keeps the chosen voice's own accent.
			choices=[_("The voice's own")] + [name for accent, name in VOICE_CHANGER_ACCENTS],
		)
		accent = saved.get("accent")
		self._accentList.SetSelection(accents.index(accent) + 1 if accent in accents else 0)
		# Translators: label of how much of the accent Voice Changer v2 uses, from 0 to 100.
		self._accentSpin = self._addPercent(_("Accent stre&ngth in percent:"), saved.get("accentStrength"))
		# Translators: label of how much of the voice's intonation Voice Changer v2 uses, from 0 to 100.
		self._melodySpin = self._addPercent(_("Mel&ody strength in percent:"), saved.get("melodyStrength"))
		# Translators: label of how much of the voice's speaking rate and pauses Voice Changer v2 uses, from 0 to 100.
		self._cadenceSpin = self._addPercent(_("&Cadence strength in percent:"), saved.get("cadenceStrength"))
		self._voiceSettings = _VoiceSettings(
			self, saved.get("voiceSettings") or {}, VOICE_CHANGER_V1_SETTINGS
		)
		# Translators: button that sends the recording to ElevenLabs to change its voice.
		self._addJobControls(_("C&hange voice"))
		self._addAudioResult()
		self._runButton.Disable()
		self._enableOptions()
		self._setStatus(_("Loading voices..."), speak=False)
		self.account.whenLoaded(self._onAccount)

	def _addPercent(self, label, value):
		return self.helper.addLabeledControl(label, wx.SpinCtrl, min=0, max=100, initial=int(value or 0))

	def _model(self):
		selection = self._modelList.GetSelection()
		return self._modelIds[selection] if 0 <= selection < len(self._modelIds) else None

	def _enableOptions(self):
		"""Enables the settings the chosen model and mode take."""
		v2 = _isVoiceChangerV2(self._model())
		singing = self._modeList.GetSelection() == 1
		self._modeList.Enable(v2)
		self._pitchSpin.Enable(v2 and singing)
		for control in (self._accentList, self._accentSpin, self._melodySpin, self._cadenceSpin):
			control.Enable(v2 and not singing)
		self._voiceSettings.enable(VOICE_CHANGER_V1_SETTINGS if self._model() and not v2 else ())

	def _onAccount(self, account):
		if not self:
			return
		if account.error:
			self._setStatus(account.error, speak=False)
			return
		saved = _settings.get("voiceChanger") or {}
		self._voice.fill(account.shownVoices(), saved.get("voice") or _synthSetting("voice"))
		models = account.modelsFor("can_do_voice_conversion") or list(VOICE_CHANGER_MODELS)
		self._modelIds = [modelId for modelId, name in models]
		self._modelList.SetItems([name for modelId, name in models])
		model = saved.get("model")
		if model not in self._modelIds:
			# Voice Changer v2 or a multilingual model, which take every language, until another is chosen.
			model = next((modelId for modelId in self._modelIds if _isVoiceChangerV2(modelId)), None) or next(
				(modelId for modelId in self._modelIds if "multilingual" in modelId), None
			)
		self._modelList.SetSelection(self._modelIds.index(model) if model in self._modelIds else 0)
		self._modelList.Enable()
		self._enableOptions()
		self._runButton.Enable()
		self._setStatus("", speak=False)

	def _request(self):
		accent = self._accentList.GetSelection()
		options = {
			"voice": self._voice.selected,
			"model": self._model(),
			"removeNoise": self._denoiseCheck.GetValue(),
			"mode": "singing" if self._modeList.GetSelection() == 1 else "speech",
			"pitch": self._pitchSpin.GetValue(),
			"accent": VOICE_CHANGER_ACCENTS[accent - 1][0] if accent > 0 else None,
			"accentStrength": self._accentSpin.GetValue(),
			"melodyStrength": self._melodySpin.GetValue(),
			"cadenceStrength": self._cadenceSpin.GetValue(),
			"voiceSettings": self._voiceSettings.options(),
		}
		with _settings.editing() as settings:
			settings["voiceChanger"] = options
		fields = [("model_id", options["model"]), ("remove_background_noise", options["removeNoise"])]
		if _isVoiceChangerV2(options["model"]):
			# Only what differs from the defaults, and only what the mode takes, as the rest is refused.
			fields.append(("voice_changer_mode", options["mode"]))
			if options["mode"] == "singing":
				if options["pitch"]:
					fields.append(("pitch_shift_semitones", options["pitch"]))
			else:
				if options["accent"]:
					fields.append(("target_accent", options["accent"]))
				for field, key in (
					("accent_strength", "accentStrength"),
					("melody_strength", "melodyStrength"),
					("cadence_strength", "cadenceStrength"),
				):
					if options[key]:
						fields.append((field, options[key] / 100))
		voiceSettings = self._voiceSettings.values(options["model"])
		if voiceSettings:
			fields.append(("voice_settings", json.dumps(voiceSettings)))
		return f"/v1/speech-to-speech/{options['voice']}", fields


class _VoiceIsolatorTab(_FileAudioTab):
	"""Takes the speech out of audio or video files, without background noise and music."""

	# Translators: the tab in the ElevenLabs Tools dialog that removes background noise from speech.
	title = _("Voice isolator")
	fileField = "audio"
	choosesFormat = False

	def makeControls(self):
		# Translators: label of the box for the audio or video files to take the speech from.
		self._addFileBox(_("Audio or video &files, one per line:"))
		# Translators: button that sends the file to ElevenLabs to take the speech out of it.
		self._addJobControls(_("&Isolate voice"))
		self._addAudioResult()

	def _request(self):
		return "/v1/audio-isolation", []


class _SoundEffectsTab(_AudioToolTab):
	"""Makes a sound effect from a description of it."""

	# Translators: the tab in the ElevenLabs Tools dialog that makes sound effects from a description.
	title = _("Sound effects")

	def makeControls(self):
		helper = self.helper
		saved = _settings.get("soundEffects") or {}
		# Translators: label of the box describing the sound effect to make, e.g. "rain on a tin roof".
		helper.addItem(wx.StaticText(self, label=_("&Description:")))
		self._description = helper.addItem(
			wx.TextCtrl(self, style=wx.TE_MULTILINE, size=(550, 80)), flag=wx.EXPAND
		)
		self._length = helper.addLabeledControl(
			# Translators: label of the box for how long the sound effect lasts.
			_("&Length in seconds, 0 for automatic:"),
			wx.SpinCtrl,
			min=0,
			max=SOUND_EFFECT_MAX_SECONDS,
			initial=int(saved.get("length", 0)),
		)
		# Translators: checkbox that makes a sound effect that can be repeated without a gap.
		self._loopCheck = helper.addItem(wx.CheckBox(self, label=_("L&oop seamlessly")))
		self._loopCheck.SetValue(bool(saved.get("loop", False)))
		self._influence = helper.addLabeledControl(
			# Translators: label of how closely a sound effect follows its description, from 0 to 100.
			_("How closely to &follow the description, in percent:"),
			wx.SpinCtrl,
			min=0,
			max=100,
			initial=int(saved.get("influence", SOUND_EFFECT_INFLUENCE)),
		)
		self._modelIds = [modelId for modelId, name in SOUND_EFFECT_MODELS]
		self._modelList = helper.addLabeledControl(
			_("&Model:"), wx.Choice, choices=[name for modelId, name in SOUND_EFFECT_MODELS]
		)
		model = saved.get("model")
		self._modelList.SetSelection(self._modelIds.index(model) if model in self._modelIds else 0)
		# Translators: button that sends the description to ElevenLabs to make the sound effect.
		self._addJobControls(_("&Generate"))
		self._addAudioResult()

	def _prepare(self):
		description = self._description.GetValue().strip()
		if not description:
			# Translators: shown when Generate is pressed without a description of the sound.
			showError(self, _("Describe the sound first."))
			self._description.SetFocus()
			return None
		options = {
			"length": self._length.GetValue(),
			"loop": self._loopCheck.GetValue(),
			"influence": self._influence.GetValue(),
			"model": self._modelIds[self._modelList.GetSelection()],
		}
		with _settings.editing() as settings:
			settings["soundEffects"] = options
		payload = {"text": description, "model_id": options["model"]}
		# Without a length, ElevenLabs picks one that suits the description.
		if options["length"]:
			payload["duration_seconds"] = options["length"]
		if options["loop"]:
			payload["loop"] = True
		if options["influence"] != SOUND_EFFECT_INFLUENCE:
			payload["prompt_influence"] = options["influence"] / 100

		def run(key, cancel, report):
			def request(outputFormat):
				return _api.postJsonForAudio(
					f"/v1/sound-generation?output_format={outputFormat}", key, cancel, payload
				)[0]

			audio, outputFormat = _requestAudio(self.account, request)
			return _audioResult([audio], outputFormat), None

		# Translators: shown and spoken while ElevenLabs makes the sound effect.
		return [_Job(run, _("Generating the sound..."))]


def _dubFailed(item):
	"""A _ToolFailed for a dubbing project or language target that failed, with ElevenLabs' reason."""
	error = item.get("error") or {}
	reason = error.get("message") or ""
	if _api.isOutOfCredits(error.get("code"), reason):
		return _ToolFailed(_creditsMessage(reason, isFile=True), outOfCredits=True)
	# Translators: shown when ElevenLabs couldn't dub a file; its reason follows.
	return _ToolFailed(" ".join((_("ElevenLabs could not dub the file."), reason)).strip())


class _DubbingTab(_AudioToolTab):
	"""Dubs the speech in audio or video files, or links to them, into another language.
	ElevenLabs makes a dubbing project of each, which this follows until the dubbed audio
	track and its subtitles can be fetched. The project stays on the account."""

	# Translators: the tab in the ElevenLabs Tools dialog that dubs a recording into another language.
	title = _("Dubbing")
	sendsFiles = True

	def makeControls(self):
		helper = self.helper
		saved = _settings.get("dubbing") or {}
		self._addFileBox(_("Audio or video &files, or links to them, one per line:"))
		languages = _languages()
		self._sourceIds = [langId for langId, name in languages]
		self._sourceList = helper.addLabeledControl(
			# Translators: label of the box choosing the language spoken in the file to dub.
			_("S&ource language:"),
			wx.Choice,
			choices=[name for langId, name in languages],
		)
		source = saved.get("source")
		self._sourceList.SetSelection(self._sourceIds.index(source) if source in self._sourceIds else 0)
		# A target has to be chosen, so automatic, which is first, is left out.
		del languages[0]
		self._targetIds = [langId for langId, name in languages]
		self._targetList = helper.addLabeledControl(
			# Translators: label of the box choosing the language to dub the file into.
			_("T&arget language:"),
			wx.Choice,
			choices=[name for langId, name in languages],
		)
		# NVDA's own language, until another is chosen.
		target = saved.get("target") or languageHandler.getLanguage().split("_")[0]
		self._targetList.SetSelection(self._targetIds.index(target) if target in self._targetIds else 0)
		self._modelIds = [modelId for modelId, name in DUBBING_MODELS]
		self._modelList = helper.addLabeledControl(
			_("&Model:"), wx.Choice, choices=[name for modelId, name in DUBBING_MODELS]
		)
		model = saved.get("model")
		self._modelList.SetSelection(self._modelIds.index(model) if model in self._modelIds else 0)
		self._modelList.Bind(wx.EVT_CHOICE, lambda evt: self._enableOptions())
		self._similarity = helper.addLabeledControl(
			# Translators: label of how much the voices in a dub sound like the original speakers.
			_("Speake&r similarity, from 0 to 10:"),
			wx.SpinCtrl,
			min=0,
			max=10,
			initial=int(saved.get("similarity", DUBBING_SIMILARITY)),
		)
		self._termsBox = helper.addLabeledControl(_("Words to l&isten for, separated by commas:"), wx.TextCtrl)
		self._termsBox.SetValue(saved.get("terms") or "")
		self._enableOptions()
		# Translators: button that sends the file or link to ElevenLabs to be dubbed.
		self._addJobControls(_("&Dub"))
		self._addAudioResult()
		buttons = self.helper.addItem(guiHelper.ButtonHelper(wx.HORIZONTAL))
		# Translators: button that saves the subtitles of a dub.
		self._subtitlesButton = buttons.addButton(self, label=_("Save s&ubtitles..."))
		self._subtitlesButton.Bind(wx.EVT_BUTTON, self._onSaveSubtitles)

	def _enableOptions(self):
		# Only v2 and later take how similar the speakers are.
		self._similarity.Enable(self._modelIds[self._modelList.GetSelection()] != "dubbing_v1")

	def _showResult(self):
		super()._showResult()
		self._subtitlesButton.Enable(self._result is not None and self._result.data[1] is not None)

	def _prepare(self):
		sources = self._sources(_("Choose an audio or video file, or enter a link to one."), links=True)
		if sources is None:
			return None
		options = {
			"source": self._sourceIds[self._sourceList.GetSelection()],
			"target": self._targetIds[self._targetList.GetSelection()],
			"model": self._modelIds[self._modelList.GetSelection()],
			"similarity": self._similarity.GetValue(),
			"terms": self._termsBox.GetValue().strip(),
		}
		with _settings.editing() as settings:
			settings["dubbing"] = options
		fields = [("model_id", options["model"])]
		if options["source"] != "auto":
			fields.append(("source_language", options["source"]))
		fields.extend(("keyterms", term) for term in _terms(options["terms"]))
		similarity = options["similarity"] if self._similarity.IsEnabled() else DUBBING_SIMILARITY
		return [self._job(source, fields, options["target"], similarity) for source in sources]

	def _job(self, source, fields, targetLanguage, similarity):
		isLink = _isLink(source)
		# The project can make its first language target itself, but only with the usual similarity.
		withProject = similarity == DUBBING_SIMILARITY
		fields = fields + ([("target_language", targetLanguage)] if withProject else [])
		fields += [("source_url", source)] if isLink else []
		files = [] if isLink else [("file", source)]

		def run(key, cancel, report):
			project = _api.postForm("/v1/dubbing/project", key, cancel, fields, files, self.uploadProgress(report))
			projectId = project["project_id"]
			log.info(f"ElevenLabs: dubbing project {projectId} created")
			if not withProject:
				target = _api.postJson(f"/v1/dubbing/project/{projectId}/language", key, cancel, {
					"target_language": targetLanguage,
					"voice_settings": {"cloning_strength": similarity},
				})
				project["language_ids"] = [target["language_id"]]
			target = self._followDub(key, cancel, report, project)
			outputs = target.get("outputs") or {}
			if not outputs.get("lossless_audio"):
				raise _dubFailed(target)
			# Translators: shown and spoken while a finished dub is fetched from ElevenLabs.
			report(0, _("Downloading the result..."))
			audioPath = _tempPath("flac")
			_api.download(outputs["lossless_audio"], audioPath, cancel, lambda got, total: report(
				got * 100 // total if total else 100
			))
			subtitlesPath = None
			if outputs.get("subtitles"):
				subtitlesPath = _tempPath("vtt")
				try:
					_api.download(outputs["subtitles"], subtitlesPath, cancel)
				except _api.ApiError as e:
					# The dub is still worth having without them.
					log.warning(f"ElevenLabs: could not fetch the dub's subtitles. {e}")
					subtitlesPath = None
			return audioPath, subtitlesPath

		return _Job(
			run,
			_("Sending the link to ElevenLabs...") if isLink else _("Sending the file to ElevenLabs..."),
			label=source if isLink else os.path.basename(source),
			# Named after the file and the language, without overwriting the file.
			name=f"{_sourceName(source)} - {targetLanguage}",
			source=source,
		)

	@staticmethod
	def _followDub(key, cancel, report, project):
		"""Waits for the project's language target to finish, and returns it. Runs in the job's thread."""
		projectId = project["project_id"]
		said = None
		while True:
			if project.get("status") == "failed":
				raise _dubFailed(project)
			languageIds = project.get("language_ids") or []
			# Listed once the project has read in the file; until then only the project is asked.
			target = None
			if languageIds:
				target = _api.getJson(f"/v1/dubbing/project/{projectId}/language/{languageIds[0]}", key)
				if target.get("status") == "failed":
					if (target.get("error") or {}).get("code") == "project_failed":
						# Only the project says why.
						target = _api.getJson(f"/v1/dubbing/project/{projectId}", key)
					raise _dubFailed(target)
				# Stale means edited on the website since, which still leaves this output.
				if target.get("status") in ("completed", "stale") and target.get("outputs"):
					return target
			if (target or project).get("status") == "processing":
				# Translators: shown and spoken while ElevenLabs dubs the file.
				message = _("Dubbing...")
			else:
				# Translators: shown and spoken while ElevenLabs reads in the file before dubbing it.
				message = _("Preparing the file...")
			# Several statuses read the same to the user, who hears each message once.
			if message != said:
				said = message
				report(100, message)
			if cancel.wait(DUBBING_POLL_SECONDS):
				raise _api.Cancelled()
			if target is None:
				project = _api.getJson(f"/v1/dubbing/project/{projectId}", key)

	def _onSaveSubtitles(self, evt):
		result = self._result
		dialog = wx.FileDialog(
			self,
			# Translators: title of the dialog saving the subtitles of a dub.
			_("Save subtitles"),
			defaultFile=f"{result.name}.vtt",
			wildcard="WebVTT (*.vtt)|*.vtt",
			style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT,
		)
		try:
			if dialog.ShowModal() != wx.ID_OK:
				return
			path = dialog.GetPath()
		finally:
			dialog.Destroy()
		try:
			shutil.copyfile(result.data[1], path)
		except OSError:
			self._saveFailed(path)
			return
		ui.message(_("Saved"))


# The tools' tabs, in the order they're shown.
TABS = (_SpeechToTextTab, _TextToAudioTab, _VoiceChangerTab, _VoiceIsolatorTab, _SoundEffectsTab, _DubbingTab)


class ToolsDialog(wx.Dialog):
	"""A tab for each tool. Each tab is a _ToolTab.

	Not NVDA's SettingsDialog, where Enter presses OK wherever the focus is, even
	on a tool's own buttons."""

	def __init__(self, parent):
		super().__init__(parent, title=TITLE, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		self._notebook = wx.Notebook(self)
		account = _Account()
		for tabClass in TABS:
			self._notebook.AddPage(tabClass(self._notebook, account), tabClass.title)
		mainSizer.Add(self._notebook, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		buttons = self.CreateSeparatedButtonSizer(wx.CLOSE)
		mainSizer.Add(buttons, flag=wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, border=guiHelper.BORDER_FOR_DIALOGS)
		for tab in self._tabs():
			tab.SetMinSize(wx.Size(-1, tab.GetSizer().GetMinSize().height))
		self.SetSizerAndFit(mainSizer)
		size = self.GetSize()
		screenHeight = wx.GetClientDisplayRect().height
		if size.height > screenHeight:
			# The tabs scroll instead.
			self.SetMinSize(wx.Size(size.width, -1))
			self.SetSize(wx.Size(size.width, screenHeight))
		self.SetEscapeId(wx.ID_CLOSE)
		self.Bind(wx.EVT_BUTTON, self._onClose, id=wx.ID_CLOSE)
		# Also Alt+F4 and the title bar's close button.
		self.Bind(wx.EVT_CLOSE, self._onClose)
		self.CentreOnScreen()
		# On the tabs, so the first thing heard is which tab is open.
		self._notebook.SetFocus()

	def _tabs(self):
		return [self._notebook.GetPage(index) for index in range(self._notebook.GetPageCount())]

	def _canClose(self):
		"""Whether the dialog may close, asking the user first if a job is running or a
		result hasn't been saved."""
		tabs = self._tabs()
		if any(tab.busy for tab in tabs):
			# Translators: asked when closing the ElevenLabs Tools dialog while a tool's job runs.
			return confirm(self, _("A job is running. Stop it and close?"))
		if any(tab.unsaved for tab in tabs):
			# Translators: asked when closing the ElevenLabs Tools dialog with a result that hasn't been saved.
			return confirm(self, _("Some results haven't been saved. Close anyway?"))
		return True

	def _onClose(self, evt):
		# NVDA asks every window to close as it exits, also this one once it's closed.
		if _dialog is self and self._canClose():
			self.close()

	def close(self):
		"""Stops the jobs and closes the dialog without asking."""
		global _dialog
		_dialog = None
		try:
			for tab in self._tabs():
				tab.terminate()
		finally:
			self.Destroy()
