# ElevenLabsTTS

NVDA driver for the ElevenLabs Text-to-Speech API

## What is this?

This add-on gives NVDA an ElevenLabs speech synthesizer. It uses the ElevenLabs Text-to-Speech API to generate speech, so you'll need to create an API key for your ElevenLabs account to use it. The add-on works out the details of your account by itself, such as the best audio output format you have and which voices you can use.

## How to install

1) Create an API key for your ElevenLabs account on the website. If you restrict the key's permissions, it needs at least text to speech and reading voices; reading models and your subscription are used as well.
2) Install the add-on and restart NVDA.
3) Open NVDA's settings (NVDA+N, Preferences, Settings) and go to the ElevenLabs TTS category. Press "Add API key...", type a name for the key, such as "Personal", paste the key and press Enter. The key is checked with ElevenLabs before it's saved.
4) Select ElevenLabs as your synthesizer. It only shows up in the synthesizer list once a key is set. Settings such as the audio output format are worked out from your account automatically.

Your keys are stored encrypted for your Windows user in elevenlabs_settings.json in your NVDA configuration folder, so they only work for the same Windows user on the same computer.

The add-on works with NVDA 2023.1 and later. Speeds ElevenLabs can't deliver itself are made with a time stretcher that comes with NVDA from version 2025.1. In older versions, the rate covers only ElevenLabs' own speeds, from 0.7 to 1.2 times normal speed, "Rate boost" isn't shown, and the rate isn't shown at all for models without a speed setting, such as Eleven v3 and v4.

## Several API keys

You can save several API keys, for example for different ElevenLabs accounts, and choose which one to use in the "API key" list in the ElevenLabs TTS category. The key you choose is used once you press OK or Apply, and ElevenLabs is loaded again with it if it's your synthesizer. Use "Rename..." to change the name of the key chosen in the list, and "Remove" to remove it. These two take effect at once. If you remove the key in use, the first key left is used instead.

The add-on remembers what it has worked out about each key's account, such as the audio format and which voices and models can be used, so switching between keys doesn't mean checking everything again. Voice and other settings in NVDA's voice settings are shared by all keys, so a voice that isn't on the account you switch to is replaced by one that is.

A key saved by an earlier version is kept, without a name. Give it one with "Rename...".

If you used version 1.3 or earlier, the add-on no longer reads elevenlabs_settings.txt, so you'll need to set your key again as above. After that, you can delete the old file, which still holds your key in plain text.

## Saving credits: a separate synthesizer for navigation

Every word ElevenLabs speaks costs credits, and that includes menus, key echo and moving around a web page. To spend them only on what you actually want to read, choose a "Synthesizer for navigation" in the ElevenLabs TTS category of NVDA's settings. That synthesizer then speaks everything else, and ElevenLabs only reads say all (NVDA+down arrow on the desktop layout, NVDA+a on the laptop layout, and the other say all commands). Find the article you want to read and start say all, and you'll hear it in your ElevenLabs voice. Stop it and you're straight back to the other synthesizer. Both stay loaded, so switching between them doesn't slow anything down.

This option is off by default ("None").

The synthesizer for navigation speaks with the voice, rate, pitch and other settings it already has in NVDA. The synth settings ring holds both synthesizers' settings, with the synthesizer's name in front of each setting's name.

Only a say all you start yourself uses ElevenLabs. For example, "Automatic say all on page load" in browse mode is read by the synthesizer for navigation. On the other hand, anything NVDA says while say all is reading, such as a notification, is spoken by ElevenLabs.

If the synthesizer for navigation can't be loaded, eSpeak takes its place, and NVDA tells you so.

If ElevenLabs stops working, for example because you've run out of credits or your key no longer works, the synthesizer for navigation reads say all for the rest of the session, and the add-on stops asking ElevenLabs. If ElevenLabs can't be reached or its servers fail, the other synthesizer reads any sentence ElevenLabs couldn't, and the add-on gives up on ElevenLabs after three such sentences in a row. To try ElevenLabs again, choose another API key, press NVDA+shift+v, or select ElevenLabs again.

The same goes for starting NVDA with ElevenLabs selected: if ElevenLabs can't be used, the synthesizer for navigation speaks everything, including say all. This only happens while the synthesizer for navigation is switched on. If it is switched off, or if ElevenLabs stops working and you then switch it off, NVDA uses another synthesizer instead. Selecting ElevenLabs in NVDA's synthesizer dialog when it can't be used still gives an error, as before.

One thing to be aware of: a configuration profile that selects another synthesizer, such as a profile for say all, unloads ElevenLabs completely, and the synthesizer for navigation goes with it.

## Switching voice with tags

While "Enable audio tags" is checked in NVDA's voice settings, a voice tag such as [voice="name"] switches to another voice on your account in the middle of the text. Everything after the tag is read with that voice until the next voice tag, also from line to line in say all. When you stop speech, the voice chosen in the voice settings is used again. The checkbox is only shown for models that take audio tags, which are Eleven v3 and v4.

The name doesn't have to be complete: [voice="name"] also finds a voice named "name - calm narrator". You can use the voice's ID as well, and [voice=""] goes back to the voice chosen in the voice settings.

[voice=random], without quotes, switches to a random voice from the voice list, other than the one speaking, so it follows "Voices to show" in the ElevenLabs TTS category of NVDA's settings. Each such tag picks again, so the same text may be read with another voice the next time. With quotes, [voice="random"] is an ordinary tag that finds a voice named "random". A tag naming a voice that isn't on your account, or that the chosen model can't use, is skipped and noted in NVDA's log.

Note: Activating "Enable audio tags" also lets you use tags supported by the ElevenLabs API, although tags such as [whispers] stay with the voice they were given to, so a new voice starts without them.

## Voice list

ElevenLabs' built-in voices come first in the voice list, followed by your custom voices, each in alphabetical order. Custom voices are all the other voices on your account, such as voices you cloned, designed or added from the Voice Library.

To list only one of the two groups, choose "Built-in voices only" or "Custom voices only" under "Voices to show" in the ElevenLabs TTS category of NVDA's settings. If you have no usable voices of the chosen kind, all voices are listed. Voice tags can still switch to any voice on your account, except [voice=random], which only picks from the list.

## Cache

While "Cache utterances" is checked in NVDA's voice settings, which it is by default, the add-on keeps the audio of what ElevenLabs has spoken. When the same text is spoken again with the same voice, model and settings, it's played from the cache, without asking ElevenLabs and without spending credits. In say all, the text around each sentence is sent along with it, so a sentence only comes from the cache if the text around it is the same too.

The cache is kept in memory and holds about six minutes of audio, dropping what was used least recently first. It is emptied when NVDA exits, and when you uncheck the box.

## ElevenLabs Tools

"ElevenLabs Tools..." in NVDA's Tools menu, or NVDA+control+e, opens a dialog with more of what ElevenLabs can do, each tool on its own tab. Switch tabs with control+tab. The tools work whether or not you're using the synth, with the API key chosen in the ElevenLabs TTS category of NVDA's settings. If the key's permissions are restricted, it needs each tool you use as well.

A tool sends what you give it to ElevenLabs when you press its button. While it works, its settings are hidden, a progress bar and a status line show how it's going, and NVDA tells you when it's done. "Stop" stops a job that is running. Once everything has been sent, ElevenLabs may still finish the job and count it towards your usage, though the add-on ignores the result. The tools count towards your usage as they do on the ElevenLabs website.

If Windows can't play a result inside NVDA, "Play" opens it in your default player instead. Close the dialog with "Close" or Escape. If a job is running, or a result hasn't been saved, you're asked first. If NVDA exits or restarts, the dialog closes without asking.

If your account doesn't have enough credits for something, the tool says so. ElevenLabs doesn't let the add-on see whether automatic top-up is on, so the add-on never holds a file back itself: it always sends it, and lets ElevenLabs decide.

### Several files at once

All the tools but Sound effects can process several files, one at a time. Choose them together with "Browse...", or type or paste one path on each line. For Speech to text and Dubbing, a line can also be a link. NVDA tells you which file is being processed. In Text to audio, choose several files with "Open text file...", and a "Text file" list lets you switch between them to read or change them first.

Each file gets its own result. Choose between them in the "Results" list, or save them all in a folder with "Save all...", which never overwrites files that are already there. Transcripts are then saved both as text and as subtitles.

If a file fails, the others are still processed, unless the account runs out of credits or the API key is refused. Afterwards, only the files that aren't done are left in the box, so you can try again without paying twice for the rest. The same goes if you press "Stop".

### Speech to text

The Speech to text tab writes down what is said in an audio or video file. Choose the file with "Browse...", or type its path or a link to it, such as a YouTube video, and press "Transcribe". The language is detected by itself, but choosing it may make the transcript more accurate. "Mark speakers" puts each speaker's turn on a line of its own, such as "Speaker 1: ...", "Mark sounds such as laughter" adds sounds in brackets, and "Leave out filler words" drops words such as "um" and false starts. The choices are remembered for next time.

With "Mark speakers" checked, you can also set the number of speakers, which is the most there can be, and use the speakers' names instead of their numbers where ElevenLabs can tell them from what is said. "Write numbers as" chooses between digits and words, with Scribe v3 only. Under "Words to listen for", enter names and terms ElevenLabs should recognize, separated by commas. ElevenLabs charges 20% extra for a transcript when you use this.

Once the transcript is ready, NVDA moves to it, so you can read it with the arrow keys. Save it with "Save as...", as text or as subtitles in SRT format, or copy it with "Copy".

### Text to audio

The Text to audio tab reads a text with one of your ElevenLabs voices and keeps it as an audio file, for example to listen to an article on your phone, or to use the voice in a video. Type or paste the text, or press "Open text file..." to fetch it from a file. Choose the voice and model, which start out as those in NVDA's voice settings, and press "Create audio". The number of characters is shown below the text, as that's what the credits are counted by.

Voice tags work as they do in the synthesizer, so [voice="name"] switches voice in the middle of the text, [voice=random] switches to a random voice from the voice list, and [voice=""] goes back to the voice you chose. Audio tags work with the models that take them, Eleven v3 and v4. The voice's own settings on the ElevenLabs website are used, not those in NVDA's voice settings, unless you uncheck "Use the voice's own settings" and choose the stability, clarity, style, speed and speaker boost yourself. You can also choose the language and the text normalization. Only what the chosen model takes is available. A long text is sent in parts, and you hear which part is being read.

Once the audio is ready, press "Play" to listen to it, and again to stop, and "Save as..." to save it as a WAV file. WAV is used where your plan allows it, in the best quality it allows, otherwise MP3. The add-on remembers which works for each API key, and tries the best again if your plan changes.

### Voice changer

The Voice changer tab makes the speech in a recording sound like one of your ElevenLabs voices, while keeping how it was said: the timing, the emotion and the intonation. Choose the audio file, the voice and the model, which starts out as Voice Changer v2, or v1 multilingual if your account doesn't have v2, and press "Change voice". "Remove background noise" cleans up the recording first. As with Text to audio, "Play" plays the result and "Save as..." saves it as a WAV file where your plan allows it, named after the recording.

ElevenLabs takes 5 minutes at a time, so a longer WAV or MP3 file is cut into parts that are changed one by one and joined again. A WAV file is cut at the quietest moment near each cut, and an MP3 file just before 5 minutes, which can fall in the middle of a word. Other formats are sent whole.

Voice Changer v2 has more settings, which are only available when it's the chosen model:

* Mode: Speech, or Singing, which keeps the key of the song.
* Pitch shift in semitones: moves singing up or down by up to 24 semitones, or two octaves.
* Accent: the accent to give the speech, either the voice's own or one of eight others, such as British or Indian.
* Accent strength in percent: how much of that accent to use. At 0 the speaker keeps their own accent.
* Melody strength in percent: how much of the voice's own intonation to use instead of the speaker's.
* Cadence strength in percent: how much of the voice's own speaking rate and pauses to use instead of the speaker's. This can make the result longer or shorter.

The accent, melody and cadence settings are for speech only, and the pitch shift for singing only. With a v1 model, you can instead uncheck "Use the voice's own settings" and choose the stability, clarity, style and speaker boost. The tab remembers your choices for next time.

### Voice isolator

The Voice isolator tab takes the speech out of an audio or video file, leaving out background noise, music and other sounds, for example to clean up a recording made outdoors. Choose the file and press "Isolate voice". "Play" plays the result and "Save as..." saves it, named after the file, in the format ElevenLabs sends it in, as the voice isolator can't be asked for WAV.

### Sound effects

The Sound effects tab makes a sound from a description, such as "rain on a tin roof" or "a door creaking open in an old house". Type the description and press "Generate". ElevenLabs works out how long the sound should be, unless you set a length of up to 30 seconds. "Loop seamlessly" makes a sound that can be repeated without a gap, such as background noise. "How closely to follow the description" starts at 30 percent; a higher number gives a sound closer to the description, but less variation between tries. "Play" plays the sound and "Save as..." saves it as a WAV file where your plan allows it.

### Dubbing

The Dubbing tab translates the speech in an audio or video file into another language, spoken in the original speakers' voices. Choose the file, or type a link to it, the language spoken in it, which can be detected by itself, and the language to dub it into, which starts out as NVDA's. Then press "Dub".

You can also choose the dubbing model, how much the voices should sound like the original speakers, from 0 to 10, with Dubbing v2 and later, and names and terms to listen for, separated by commas. ElevenLabs works out the number of speakers itself: its current dubbing API has no setting for it.

ElevenLabs makes a dubbing project of the file, and the tab follows it, so you hear when the file is being prepared and when it is being dubbed. This can take several minutes for a long file. Once it's done, "Play" plays the dubbed audio, and "Save as..." saves it as a FLAC file, which loses no quality, as ElevenLabs doesn't offer dubs as WAV. "Save subtitles..." saves the translated lines as WebVTT subtitles, timed to the speech. ElevenLabs doesn't send a dubbed video, so to dub a video, put the audio and the subtitles together with the video in a video editor.

The project stays on your ElevenLabs account, where you can edit the dub on the website. "Stop" only stops the add-on following it: ElevenLabs finishes the dub anyway. Dubbing uses a good many credits, by the length of the file.

## Updates

As NVDA starts, the add-on checks whether a newer version has been released on GitHub, and if so, asks whether you want to update. If you answer Yes, the new version is downloaded, checked against its SHA256 checksum from GitHub and installed, the downloaded file is deleted, and NVDA offers to restart so the new version is used. If you answer No, that version is not offered again as NVDA starts; the next one is. You can also check at any time with the "Check for updates..." button in the ElevenLabs TTS category of NVDA's settings, and the "Automatically check for updates when NVDA starts" checkbox there turns the check at startup off.

## Keyboard commands

These commands work whenever the add-on is installed, whether or not you're using the synth.

Press NVDA+shift+u to hear how many credits you've used on your ElevenLabs account, along with your plan. If ElevenLabs refuses, for example because the API key no longer works, you hear why.

Press NVDA+shift+v to reload the list of voices and models your ElevenLabs account can use. This is handy if you've upgraded your subscription while using the add-on.

Press NVDA+shift+t to switch between the synthesizer for navigation and ElevenLabs for all speech. Switching back on uses the synthesizer you last chose in the settings.

Press NVDA+control+e to open the ElevenLabs Tools dialog.
