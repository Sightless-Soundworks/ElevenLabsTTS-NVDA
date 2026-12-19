# -*- coding: utf-8 -*-
# Requests from the ElevenLabs Tools dialog. Unlike the driver's own, they may send
# large files and take minutes, so the body is read from disk as it's sent and the
# upload can be cancelled.
#
# The leading underscore keeps NVDA from listing this module as a synthesizer.

import json
import mimetypes
import os
import uuid
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError

# Bytes read from a file at a time while it's sent.
CHUNK_SIZE = 64 * 1024
# Seconds the server may stay silent, e.g. while it transcribes a long file.
TIMEOUT = 900
# What ElevenLabs calls an account without enough credits, also with HTTP 401.
OUT_OF_CREDITS_CODES = ("insufficient_credits", "quota_exceeded")
# What its explanation may say if the error has another code, or none.
_OUT_OF_CREDITS_TERMS = ("insufficient credits", "not enough credits", "exceeds your quota", "quota exceeded")


class ApiError(Exception):
	"""A request that failed. status is the HTTP status, None if ElevenLabs couldn't be
	reached, and detail ElevenLabs' explanation, or why it couldn't be reached. code is
	ElevenLabs' name for the error, if it gave one."""

	def __init__(self, status, detail, code=None):
		super().__init__(f"HTTP {status}: {detail}" if status else detail)
		self.status = status
		self.detail = detail
		self.code = code

	@property
	def outOfCredits(self):
		# HTTP 402 may have another code, e.g. for a feature the plan doesn't have.
		return isOutOfCredits(self.code, self.detail) or (self.status == 402 and not self.code)


class Cancelled(Exception):
	"""The request was cancelled. Not an OSError, so urllib doesn't wrap it."""


def isOutOfCredits(code, detail):
	"""Whether an error's code or explanation says that the account has too few credits."""
	detail = (detail or "").lower()
	return code in OUT_OF_CREDITS_CODES or any(term in detail for term in _OUT_OF_CREDITS_TERMS)


def _apiBase():
	# The driver's, so the address is kept in one place.
	from synthDrivers.elevenlabs import API_BASE

	return API_BASE


def _quote(value):
	"""value as a quoted string in a multipart header, the way browsers send it."""
	value = value.replace("\r", " ").replace("\n", " ").replace('"', "%22")
	return f'"{value}"'.encode("utf-8")


def _formValue(value):
	if isinstance(value, bool):
		return "true" if value else "false"
	return str(value)


class _MultipartBody:
	"""A multipart/form-data body that reads its files as it's sent.

	fields are (name, value) pairs and files (name, path) pairs. cancel is an Event
	that stops the upload, and progress, if given, is called with the bytes sent and
	the total."""

	def __init__(self, fields, files, cancel, progress=None):
		self.boundary = uuid.uuid4().hex
		self._cancel = cancel
		self._progress = progress
		# bytes, or the path of a file to send.
		self._parts = []
		for name, value in fields:
			self._parts.append(
				self._header(name)
				+ b"\r\n\r\n"
				+ _formValue(value).encode("utf-8")
				+ b"\r\n"
			)
		for name, path in files:
			contentType = mimetypes.guess_type(path)[0] or "application/octet-stream"
			self._parts.append(
				self._header(name)
				+ b"; filename="
				+ _quote(os.path.basename(path))
				+ f"\r\nContent-Type: {contentType}\r\n\r\n".encode("ascii")
			)
			self._parts.append(path)
			self._parts.append(b"\r\n")
		self._parts.append(f"--{self.boundary}--\r\n".encode("ascii"))
		self.length = sum(
			os.path.getsize(part) if isinstance(part, str) else len(part) for part in self._parts
		)
		self._sent = 0
		self._file = None

	def _header(self, name):
		return f"--{self.boundary}\r\nContent-Disposition: form-data; name=".encode("ascii") + _quote(name)

	def read(self, size=-1):
		"""Up to size bytes; http.client sends the body by calling this until it's empty."""
		if self._cancel.is_set():
			self.close()
			raise Cancelled()
		size = CHUNK_SIZE if size is None or size < 0 else size
		data = b""
		while not data and self._parts:
			part = self._parts[0]
			if isinstance(part, bytes):
				data = part
				self._parts.pop(0)
			else:
				if self._file is None:
					self._file = open(part, "rb")
				data = self._file.read(min(size, CHUNK_SIZE))
				if not data:
					self.close()
					self._parts.pop(0)
		self._sent += len(data)
		if data and self._progress is not None:
			self._progress(self._sent, self.length)
		return data

	def close(self):
		if self._file is not None:
			self._file.close()
			self._file = None


def _detail(body):
	"""ElevenLabs' explanation in an error response, as plain text."""
	try:
		data = json.loads(body)
	except ValueError:
		return body.strip()[:300]
	detail = data.get("detail", data) if isinstance(data, dict) else data
	if isinstance(detail, dict):
		return str(detail.get("message") or detail.get("status") or detail)
	if isinstance(detail, list):
		# A validation error lists each field that was refused.
		return "; ".join(str(item.get("msg", item)) if isinstance(item, dict) else str(item) for item in detail)
	return str(detail)


def _code(body):
	"""ElevenLabs' name for the error in an error response, or None."""
	try:
		detail = json.loads(body)["detail"]
		# Older errors have their name in status.
		return detail.get("code") or detail.get("status")
	except (ValueError, KeyError, TypeError, AttributeError):
		return None


def _httpError(e):
	"""The ApiError for an HTTPError, with what ElevenLabs says about it."""
	try:
		body = e.read().decode("utf-8", "replace")
		return ApiError(e.code, _detail(body), _code(body))
	except Exception:
		return ApiError(e.code, "")


def _send(req, cancel):
	"""Sends req and returns (body, Content-Type) of the answer. Raises Cancelled if cancel
	is set before the answer is read, and ApiError if the request fails."""
	try:
		with urlrequest.urlopen(req, timeout=TIMEOUT) as resp:
			answer = resp.read()
			contentType = resp.headers.get("Content-Type", "")
	except HTTPError as e:
		raise _httpError(e)
	except URLError as e:
		raise ApiError(None, str(e.reason))
	except OSError as e:
		# Also a file that can't be read.
		raise ApiError(None, str(e))
	# An answer that comes after the user cancelled is ignored.
	if cancel.is_set():
		raise Cancelled()
	return answer, contentType


def _json(answer):
	try:
		return json.loads(answer.decode("utf-8"))
	except ValueError as e:
		raise ApiError(None, f"ElevenLabs sent a response that could not be read: {e}")


def _formRequest(path, key, cancel, fields, files, progress):
	"""A request with a multipart form, and its body, which must be closed."""
	try:
		body = _MultipartBody(fields, files, cancel, progress)
	except OSError as e:
		# E.g. a file that was moved since it was chosen.
		raise ApiError(None, str(e))
	req = urlrequest.Request(
		f"{_apiBase()}{path}",
		data=body,
		method="POST",
		headers={
			"xi-api-key": key,
			"Content-Type": f"multipart/form-data; boundary={body.boundary}",
			# Given, so http.client doesn't send the body in chunked encoding.
			"Content-Length": str(body.length),
		},
	)
	return req, body


def postForm(path, key, cancel, fields=(), files=(), progress=None):
	"""POSTs a multipart form to path, e.g. /v1/speech-to-text, and returns the JSON answer.

	Raises Cancelled if cancel is set before the answer is read, and ApiError if the
	request fails."""
	req, body = _formRequest(path, key, cancel, fields, files, progress)
	req.add_header("Accept", "application/json")
	try:
		answer, contentType = _send(req, cancel)
	finally:
		body.close()
	return _json(answer)


def postFormForAudio(path, key, cancel, fields=(), files=(), progress=None):
	"""Like postForm, for an endpoint that answers with audio: returns (audio, Content-Type)."""
	req, body = _formRequest(path, key, cancel, fields, files, progress)
	try:
		return _send(req, cancel)
	finally:
		body.close()


def postJsonForAudio(path, key, cancel, payload):
	"""POSTs payload as JSON to path, for an endpoint that answers with audio, and returns
	(audio, Content-Type). Raises as postForm does."""
	req = urlrequest.Request(
		f"{_apiBase()}{path}",
		data=json.dumps(payload).encode("utf-8"),
		method="POST",
		headers={"xi-api-key": key, "Content-Type": "application/json"},
	)
	if cancel.is_set():
		raise Cancelled()
	return _send(req, cancel)


def postJson(path, key, cancel, payload):
	"""Like postJsonForAudio, for an endpoint that answers with JSON."""
	answer, contentType = postJsonForAudio(path, key, cancel, payload)
	return _json(answer)


def getJson(path, key, timeout=30):
	"""GETs the JSON document at path, e.g. /v1/voices. Raises ApiError if it fails."""
	req = urlrequest.Request(
		f"{_apiBase()}{path}",
		headers={"xi-api-key": key, "Accept": "application/json"},
	)
	try:
		with urlrequest.urlopen(req, timeout=timeout) as resp:
			answer = resp.read()
	except HTTPError as e:
		raise _httpError(e)
	except (URLError, OSError) as e:
		raise ApiError(None, str(getattr(e, "reason", e)))
	return _json(answer)


def download(url, path, cancel, progress=None):
	"""Saves the file at url, e.g. a signed link to a result, as path, without the API key,
	which such a link doesn't need. Raises Cancelled and ApiError as postForm does, and
	removes what was saved if it fails."""
	try:
		with urlrequest.urlopen(urlrequest.Request(url), timeout=TIMEOUT) as resp:
			total = int(resp.headers.get("Content-Length") or 0)
			received = 0
			with open(path, "wb") as file:
				while True:
					if cancel.is_set():
						raise Cancelled()
					chunk = resp.read(CHUNK_SIZE)
					if not chunk:
						break
					file.write(chunk)
					received += len(chunk)
					if progress is not None:
						progress(received, total)
	except BaseException as e:
		try:
			os.remove(path)
		except OSError:
			pass
		if isinstance(e, HTTPError):
			raise ApiError(e.code, "")
		if isinstance(e, (URLError, OSError)):
			raise ApiError(None, str(getattr(e, "reason", e)))
		raise
