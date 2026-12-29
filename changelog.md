V3.1.4 (12/29/2026):
A voice change right after a dash, such as a hyphen or an em dash, now counts as happening in the middle of a sentence.

V3.1.3 (12/29/2026):
If you answer No to an update, you are no longer asked again each time NVDA starts, until a newer version is released.
The update check when NVDA starts can now be turned off.

V3.1.2 (12/28/2026):
A downloaded update is now checked against its SHA256 checksum from GitHub before it is installed.
Fixed a rare case where the update check could stop working until NVDA was restarted.

V3.1.1 (12/19/2026):
Small fix to the update check.

V3.1 (12/19/2026):
You can now upload multiple files for processing on each tab in the ElevenLabs Tools dialog that supports uploading of files.
More settings are now available on some tabs in the ElevenLabs Tools dialog.
Unusable dialog items are now hidden when a job is running in the ElevenLabs Tools dialog.
If you exit or restart NVDA while the ElevenLabs Tools dialog is open with an unsaved file, it will now close properly rather than just hang.
The ElevenLabs Tools dialog now displays a more informative error when a job fails due to not enough credits being available.

V3.0 (12/12/2026):
A new dialog called ElevenLabs Tools has been added to the Tools menu in NVDA. It lets you use more of the ElevenLabs API: transcribe speech to text or subtitles, turn text into an audio file, change the voice in a recording, isolate the speech from background noise, create sound effects from a description, and dub a recording into another language.
The synthesizer now asks for the best audio format first, up to 48 kHz, and tries the best format again when your plan changes.

V2.3.1 (12/10/2026):
You can now change to a random voice when using voice tags.

V2.3 (12/05/2026):
The add-on now caches audio by default, so no credits are used when speaking a phrase that has already been spoken.
You can now choose which voices to show: built-in voices, custom voices, or both. Voices are sorted alphabetically within their own group.
The add-on now checks for new updates when NVDA is started.
Earlier versions of NVDA are now supported, minimum is 2023.1 rather than 2025.1.

V2.2.1 (11/30/2026):
Voice changes in text are now sent as a dialogue rather than a new request for each new voice, unless the change happens in the middle of a sentence.

V2.2 (11/29/2026):
You can now use voice tags to change to a new voice.

V2.1.1 (11/14/2026):
The secrets module is no longer used.

V2.1 (11/14/2026):
If ElevenLabs can't be used when NVDA starts, the synthesizer for navigation now speaks everything, if one is set up and working.
NVDA should now start faster when ElevenLabs is active, due to most checks now running in the background.
You can now set up multiple API keys, and information about the account of each key is saved.

V2.0 (10/31/2026):
The API key is now set in a new ElevenLabs TTS category in NVDA's settings. The key is checked with ElevenLabs before it is saved, and is stored encrypted for your Windows user. ElevenLabs only appears in the synthesizer list once a key is set.
If you are upgrading: elevenlabs_settings.txt is no longer read, so set your key again in the new category. You can then delete the old file, which holds your key in plain text.
New option in the ElevenLabs TTS settings: a synthesizer for navigation. It speaks everything except say all, so ElevenLabs credits are only spent on what you choose to read. Press NVDA+shift+t to switch it on and off.
While a synthesizer for navigation is loaded, the settings ring holds both synthesizers' settings, named after their synthesizer.
Say all no longer pauses between sentences while the next one is fetched from ElevenLabs.
During say all, the caret now follows the speech more closely.
Say all now tells ElevenLabs which text comes before and after each request, so intonation flows from one sentence to the next.
Speech may start sooner, as the connection to ElevenLabs is kept open between utterances.
Voice settings now only show what the chosen model supports. For Eleven v3, stability is a choice of Creative, Natural or Robust.

V1.3 (10/04/2026):
All settings and messages within the add-on are now localized.
If the ElevenLabs API suddenly becomes unavailable during a session, NVDA now reverts to using eSpeak instead of becoming silent.

V1.2 (10/02/2026):
New setting: Text normalization.
The list of available models is now checked against the active account.
If a model doesn't support a particular voice for some reason, the voice is now disabled for this model.
If a model doesn't support the speed parameter, it is now handled entirely by Sonic.
A few other small improvements.

V1.1.5 (09/30/2026):
Fixed a bug where an audio tag would only apply to the first sentence after it.

V1.1.4 (09/30/2026):
Audio tags are now supported, and can be enabled in voice settings.

V1.1.3 (09/30/2026):
Speech no longer pauses suddenly in the middle of a sentence.
Splitting of long text can now be turned off in voice settings.
Long text now only splits between whole sentences, unless the sentence is longer than alowed.

V1.1.2 (09/30/2026):
Longer text strings are now split up into shorter chunks.
Maximum waiting time for faster models is now much shorter, so NVDA doesn't hang for too long.

V1.1.1 (09/29/2026):
Selecting a new voice with one of the V4 models should now work more smoothly.

V1.1 (09/29/2026):
Added option to select any ElevenLabs model.
The language box is now read in NVDA's own language.
Any parameter unavailable in the model currently being used is now hidden.

V1.0 (08/31/2026):
Initial release
