"""Hide things that should not leave this PC, before a log is saved or sent.

The same Redactor is used when a serial log is written to disk, when a report
is made and when text is handed to another program, so the saved files are
already safe to share.
"""
from __future__ import annotations

import getpass
import re
import socket
from pathlib import Path

BUILTIN = ("wifi", "email", "mac", "ipv6", "ipv4", "home-path", "hostname", "username")

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_MAC = re.compile(r"(?<![0-9A-Fa-f:])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:])")
_IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
# Full form (8 groups) or a compressed form that contains "::".
# A plain time such as 12:34:56 has neither, so it is left alone.
_IPV6 = re.compile(
    r"(?<![0-9A-Fa-f:])(?:"
    r"(?:[0-9A-Fa-f]{1,4}:){7}[0-9A-Fa-f]{1,4}"
    r"|(?:[0-9A-Fa-f]{1,4}:){1,6}:(?:[0-9A-Fa-f]{1,4}:){0,5}[0-9A-Fa-f]{1,4}"
    r"|::(?:[0-9A-Fa-f]{1,4}:){1,6}[0-9A-Fa-f]{1,4}"
    r")(?![0-9A-Fa-f:])"
)
# "ssid: xxx", "password=xxx", "SSID:my ap password:xxx" ... keep the key, hide the value.
# The value is a quoted string, or everything up to the next "key:" / "key=", a comma,
# a semicolon or the end of the line (a network name may contain spaces).
_WIFI = re.compile(
    r"(?im)\b(ssid|password|passwd|passphrase|psk)(\s*[:=]\s*)(\"[^\"]*\"|'[^']*'|.+?)"
    r"(?=\s+[A-Za-z_]\w*\s*[:=]|\s*[,;]|\s*$)"
)
# ESP-IDF's Wi-Fi library: "wifi:connected with <SSID>, aid = 1, channel 6, ..."
_WIFI_CONNECTED = re.compile(r"(?i)(\bconnected with )(.+?)(, aid = )")
# C:\Users\name, C:/Users/name, /c/Users/name, /Users/name, /home/name
_USER_DIR = re.compile(r"(?i)((?:[A-Za-z]:|/[A-Za-z])?[\\/](?:Users|home)[\\/])([^\\/\s\"'<>:|]+)")
# A name below Users may contain spaces ("C:\Users\Hanako Suzuki\..."): with a separator after
# it, everything up to that separator is the name. Tried before the rule above, and only
# with a drive in front, so that "GET /api/users/42 HTTP/1.1" keeps its end.
_USER_DIR_SPACES = re.compile(r"(?i)((?:[A-Za-z]:|/[A-Za-z])[\\/]Users[\\/])([^\\/\r\n\t\"'<>:|]+)(?=[\\/])")


def _valid_ipv4(text: str) -> bool:
    return all(int(part) <= 255 for part in text.split("."))


def _word(text: str) -> re.Pattern:
    return re.compile(r"(?i)(?<![A-Za-z0-9_])" + re.escape(text) + r"(?![A-Za-z0-9_])")


class Redactor:
    def __init__(self, builtin=BUILTIN, words=(), hostname: str | None = None,
                 username: str | None = None, home: str | None = None):
        unknown = set(builtin) - set(BUILTIN)
        if unknown:
            raise ValueError(f"unknown redact rule: {', '.join(sorted(unknown))}")
        self.builtin = set(builtin)
        # Longest first, so that a word inside a longer word does not win.
        self.words = sorted((w for w in words if w), key=len, reverse=True)
        self.hostname = socket.gethostname() if hostname is None else hostname
        self.username = getpass.getuser() if username is None else username
        self.home = str(Path.home()) if home is None else home

    def apply(self, text: str) -> str:
        for word in self.words:
            text = re.sub(re.escape(word), "<redacted>", text, flags=re.IGNORECASE)
        if "wifi" in self.builtin:
            text = _WIFI.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", text)
            text = _WIFI_CONNECTED.sub(lambda m: f"{m.group(1)}<redacted>{m.group(3)}", text)
        if "home-path" in self.builtin:
            if self.home:
                for form in {self.home, self.home.replace("\\", "/")}:
                    text = re.sub(re.escape(form), "<home>", text, flags=re.IGNORECASE)
            text = _USER_DIR_SPACES.sub(lambda m: f"{m.group(1)}<user>", text)
            text = _USER_DIR.sub(lambda m: f"{m.group(1)}<user>", text)
        if "email" in self.builtin:
            text = _EMAIL.sub("<email>", text)
        if "mac" in self.builtin:
            text = _MAC.sub("<mac>", text)
        if "ipv6" in self.builtin:
            text = _IPV6.sub("<ip>", text)
        if "ipv4" in self.builtin:
            text = _IPV4.sub(lambda m: "<ip>" if _valid_ipv4(m.group(0)) else m.group(0), text)
        if "hostname" in self.builtin and len(self.hostname) >= 3:
            text = _word(self.hostname).sub("<host>", text)
        if "username" in self.builtin and len(self.username) >= 3:
            text = _word(self.username).sub("<user>", text)
        return text
