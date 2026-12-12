# -*- coding: utf-8 -*-
# The ElevenLabs Tools dialog, opened from NVDA's Tools menu, with a tab for each
# tool that uses ElevenLabs.
#
# The leading underscore keeps NVDA from listing this module as a synthesizer.

import os
import re
import textwrap
import threading

import api
import gui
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


def _errorMessage(error):
	"""A message for the user about an ApiError, with ElevenLabs' own explanation."""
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


def _speakerNumber(speakerId):
	"""1 for ElevenLabs' speaker_0, and so on; None for an id in another form."""
	match = re.fullmatch(r"speaker_(\d+)", speakerId or "")
	return int(match.group(1)) + 1 if match else None


def _speakerLabel(speakerId):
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
	lines = []
	speaker = None
	text = ""
	for word in words:
		# Spaces come as words of their own, which don't start a speaker's turn.
		if word.get("type") != "spacing" and word.get("speaker_id") not in (None, speaker):
			if text.strip():
				lines.append(f"{_speakerLabel(speaker)}: {text.strip()}")
			speaker = word["speaker_id"]
			text = ""
		text += word.get("text", "")
	if text.strip():
		lines.append(f"{_speakerLabel(speaker)}: {text.strip()}")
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


class _ToolTab(wx.Panel):
	"""A tool's tab: what to send, a button that sends it, and the job that runs in the
	background, with a progress bar and a status line.

	Subclasses add their controls in makeControls, with _addJobControls among them,
	and define _prepare, which checks the input and returns the job to run in the
	background with the status to show, or None, and _onResult, which shows what
	the job returned."""

	def __init__(self, parent):
		super().__init__(parent)
		sizer = wx.BoxSizer(wx.VERTICAL)
		self.helper = guiHelper.BoxSizerHelper(self, sizer=sizer)
		# The running job's Event, set to stop it; None while none runs.
		self._cancel = None
		# Whether there is a result the user hasn't saved yet.
		self.unsaved = False
		self.makeControls()
		outer = wx.BoxSizer(wx.VERTICAL)
		outer.Add(sizer, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizer(outer)

	@property
	def busy(self):
		return self._cancel is not None

	def _addFileBox(self, label):
		"""A box for a file's path, with a button that browses for it. Enter starts the job."""
		box = self.helper.addLabeledControl(label, wx.TextCtrl, style=wx.TE_PROCESS_ENTER)
		box.Bind(wx.EVT_TEXT_ENTER, self._onRun)
		# Translators: button that chooses the file a tool sends to ElevenLabs.
		browseButton = self.helper.addItem(wx.Button(self, label=_("&Browse...")))
		browseButton.Bind(wx.EVT_BUTTON, lambda evt: self._browse(box))
		return box

	def _browse(self, box):
		current = box.GetValue().strip()
		dialog = wx.FileDialog(
			self,
			# Translators: title of the dialog choosing the file a tool sends to ElevenLabs.
			_("Choose a file"),
			defaultDir=os.path.dirname(current) if os.path.isfile(current) else "",
			# Translators: the file types offered when choosing a file for a tool.
			wildcard=_("Audio and video files") + f"|{MEDIA_EXTENSIONS}|" + _("All files") + "|*.*",
			style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST,
		)
		try:
			if dialog.ShowModal() == wx.ID_OK:
				box.SetValue(dialog.GetPath())
		finally:
			dialog.Destroy()
		box.SetFocus()

	def _addJobControls(self, runLabel):
		"""The button that starts the job, labelled runLabel, and one that stops it."""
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
		prepared = self._prepare()
		if prepared is None:
			return
		job, status = prepared
		cancel = self._cancel = threading.Event()
		self._runButton.Disable()
		self._stopButton.Enable()
		self._progress.SetValue(0)
		self._setStatus(status)
		threading.Thread(
			target=self._runJob,
			args=(job, key, cancel),
			name="ElevenLabsTool",
			daemon=True,
		).start()

	def _runJob(self, job, key, cancel):
		"""Runs job(key, cancel, report) in its own thread, and reports back on the GUI
		thread. job calls report(percent) or report(percent, status) as it goes."""
		state = {"percent": -1}

		def report(percent, status=None):
			# Only whole percents, so the GUI isn't flooded.
			if percent != state["percent"] or status:
				state["percent"] = percent
				wx.CallAfter(self._onProgress, cancel, percent, status)

		try:
			result = job(key, cancel, report)
		except _api.Cancelled:
			return
		except _api.ApiError as e:
			log.warning(f"ElevenLabs: {type(self).__name__} failed. {e}")
			wx.CallAfter(self._onFailed, cancel, _errorMessage(e))
			return
		except Exception:
			log.error(f"ElevenLabs: {type(self).__name__} failed", exc_info=True)
			# Translators: shown when a tool's job fails unexpectedly.
			wx.CallAfter(self._onFailed, cancel, _("The job failed. See the NVDA log for details."))
			return
		wx.CallAfter(self._onDone, cancel, result)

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
		"""Whether the job with the Event cancel still runs, in a tab that's still open."""
		return bool(self) and cancel is self._cancel and not cancel.is_set()

	def _onProgress(self, cancel, percent, status):
		if not self._isCurrent(cancel):
			return
		self._progress.SetValue(percent)
		if status:
			self._setStatus(status)

	def _endJob(self):
		self._cancel = None
		self._runButton.Enable()
		self._stopButton.Disable()
		self._progress.SetValue(0)

	def _onDone(self, cancel, result):
		if not self._isCurrent(cancel):
			return
		self._endJob()
		# Translators: shown and spoken when a tool's job has finished.
		self._setStatus(_("Done."))
		self._onResult(result)

	def _onFailed(self, cancel, message):
		if not self._isCurrent(cancel):
			return
		self._endJob()
		self._setStatus(message, speak=False)
		showError(self, message)

	def _onStop(self, evt):
		self.stop()
		self._runButton.SetFocus()

	def stop(self):
		"""Stops the running job, if any. Its answer is ignored if it still comes."""
		if self._cancel is None:
			return
		self._cancel.set()
		self._endJob()
		# Translators: shown and spoken when a tool's job is stopped.
		self._setStatus(_("Stopped."))

	def _saved(self):
		self.unsaved = False
		# Translators: spoken when a tool's result has been saved.
		ui.message(_("Saved"))

	def _saveFailed(self, path):
		log.error(f"ElevenLabs: could not save {path}", exc_info=True)
		# Translators: shown when a tool's result can't be saved.
		showError(self, _("The file could not be saved. See the NVDA log for details."))

	def terminate(self):
		self.stop()


class _SpeechToTextTab(_ToolTab):
	"""Transcribes an audio or video file, or a link to one, with ElevenLabs speech to text."""

	# Translators: the tab in the ElevenLabs Tools dialog that transcribes audio and video.
	title = _("Speech to text")

	def makeControls(self):
		# The driver's languages, named and sorted as in the voice settings.
		from synthDrivers.elevenlabs import LANGUAGES, _languageName

		saved = _settings.get("speechToText") or {}
		helper = self.helper
		# Translators: label of the box for the file or link to transcribe.
		self._source = self._addFileBox(_("Audio or video &file, or a link to one:"))
		self._modelIds = [modelId for modelId, name in SPEECH_TO_TEXT_MODELS]
		self._modelList = helper.addLabeledControl(
			# Translators: label of the box choosing a tool's model.
			_("&Model:"),
			wx.Choice,
			choices=[name for modelId, name in SPEECH_TO_TEXT_MODELS],
		)
		model = saved.get("model")
		self._modelList.SetSelection(self._modelIds.index(model) if model in self._modelIds else 0)
		languages = sorted(
			((langId, _languageName(langId, name)) for langId, name in LANGUAGES.items() if langId != "auto"),
			key=lambda item: item[1].lower(),
		)
		languages.insert(0, ("auto", _languageName("auto", LANGUAGES["auto"])))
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
		# Translators: checkbox that marks sounds such as laughter in the transcript.
		self._eventsCheck = helper.addItem(wx.CheckBox(self, label=_("Mark sounds such as laug&hter")))
		self._eventsCheck.SetValue(bool(saved.get("events", True)))
		# Translators: checkbox that leaves filler words such as "um" out of the transcript.
		self._noVerbatimCheck = helper.addItem(wx.CheckBox(self, label=_("Leave out filler &words")))
		self._noVerbatimCheck.SetValue(bool(saved.get("noVerbatim", False)))
		# Translators: button that sends the file or link to ElevenLabs to be transcribed.
		self._addJobControls(_("&Transcribe"))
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
		self._result = None
		self._enableResult()

	def _enableResult(self):
		for button in (self._saveButton, self._copyButton):
			button.Enable(bool(self._transcript.GetValue()))

	def _prepare(self):
		source = self._source.GetValue().strip()
		isLink = re.match(r"https?://", source, re.IGNORECASE) is not None
		if not source or not (isLink or os.path.isfile(source)):
			# Translators: shown when Transcribe is pressed without a file or link that can be used.
			showError(self, _("Choose an audio or video file, or enter a link to one."))
			self._source.SetFocus()
			return None
		options = {
			"model": self._modelIds[self._modelList.GetSelection()],
			"language": self._languageIds[self._languageList.GetSelection()],
			"speakers": self._speakersCheck.GetValue(),
			"events": self._eventsCheck.GetValue(),
			"noVerbatim": self._noVerbatimCheck.GetValue(),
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
		files = []
		if isLink:
			fields.append(("source_url", source))
		else:
			files.append(("file", source))
		speakers = options["speakers"]

		def job(key, cancel, report):
			result = _api.postForm("/v1/speech-to-text", key, cancel, fields, files, self.uploadProgress(report))
			return result, _transcriptText(result, speakers)

		return job, (
			# Translators: shown and spoken while a link is sent to ElevenLabs.
			_("Sending the link to ElevenLabs...") if isLink
			# Translators: shown and spoken while a file is sent to ElevenLabs.
			else _("Sending the file to ElevenLabs...")
		)

	def _onResult(self, result):
		self._result, text = result
		self.unsaved = bool(text)
		self._transcript.SetValue(text)
		self._enableResult()
		if text:
			self._transcript.SetFocus()
			self._transcript.SetInsertionPoint(0)
		else:
			# Translators: shown and spoken when ElevenLabs heard no speech.
			self._setStatus(_("ElevenLabs found no speech."))

	def _onSave(self, evt):
		source = self._source.GetValue().strip()
		isFile = os.path.isfile(source)
		dialog = wx.FileDialog(
			self,
			# Translators: title of the dialog saving the transcript.
			_("Save transcript"),
			defaultDir=os.path.dirname(source) if isFile else "",
			defaultFile=os.path.splitext(os.path.basename(source))[0] if isFile else "",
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
			content = _subtitles((self._result or {}).get("words") or [])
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
			self.unsaved = False
			# Translators: spoken when the transcript has been copied to the clipboard.
			ui.message(_("Transcript copied"))


# The tools' tabs, in the order they're shown.
TABS = (_SpeechToTextTab,)


class ToolsDialog(wx.Dialog):
	"""A tab for each tool. Each tab is a _ToolTab.

	Not NVDA's SettingsDialog, where Enter presses OK wherever the focus is, even
	on a tool's own buttons."""

	def __init__(self, parent):
		super().__init__(parent, title=TITLE, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
		mainSizer = wx.BoxSizer(wx.VERTICAL)
		self._notebook = wx.Notebook(self)
		for tabClass in TABS:
			self._notebook.AddPage(tabClass(self._notebook), tabClass.title)
		mainSizer.Add(self._notebook, proportion=1, flag=wx.EXPAND | wx.ALL, border=guiHelper.BORDER_FOR_DIALOGS)
		buttons = self.CreateSeparatedButtonSizer(wx.CLOSE)
		mainSizer.Add(buttons, flag=wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, border=guiHelper.BORDER_FOR_DIALOGS)
		self.SetSizerAndFit(mainSizer)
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
		global _dialog
		if not self._canClose():
			return
		_dialog = None
		for tab in self._tabs():
			tab.terminate()
		self.Destroy()
