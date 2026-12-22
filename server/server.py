#!/usr/bin/env python3
"""LLM Server Manager control server."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen


# abspath keeps mapped drive letters on Windows; resolve() can turn them into UNC paths
# which break stdout capture from child Python processes.
HERE = Path(os.path.abspath(__file__)).parent
CONFIG_PATH = HERE / "config.json"
CONFIG_EXAMPLE_PATH = HERE / "config.example.json"
INSTANCES_PATH = HERE / "instances.json"
OUTPUT_CAP = 256 * 1024
IS_WINDOWS = sys.platform == "win32"

import base64

_LLAMA_UPDATE_B64 = """
IyEvdXNyL2Jpbi9lbnYgcHl0aG9uMw0KIiIiRG93bmxvYWQgYW5kIGluc3RhbGwgb2ZmaWNpYWwg
bGxhbWEuY3BwIHJlbGVhc2UgYmluYXJpZXMuIiIiDQoNCmZyb20gX19mdXR1cmVfXyBpbXBvcnQg
YW5ub3RhdGlvbnMNCg0KaW1wb3J0IGpzb24NCmltcG9ydCBvcw0KaW1wb3J0IHBsYXRmb3JtDQpp
bXBvcnQgc2h1dGlsDQppbXBvcnQgc3VicHJvY2Vzcw0KaW1wb3J0IHN5cw0KaW1wb3J0IHRhcmZp
bGUNCmltcG9ydCB0aHJlYWRpbmcNCmltcG9ydCB0aW1lDQppbXBvcnQgemlwZmlsZQ0KZnJvbSBw
YXRobGliIGltcG9ydCBQYXRoDQpmcm9tIHR5cGluZyBpbXBvcnQgQW55LCBDYWxsYWJsZQ0KZnJv
bSB1cmxsaWIuZXJyb3IgaW1wb3J0IEhUVFBFcnJvciwgVVJMRXJyb3INCmZyb20gdXJsbGliLnJl
cXVlc3QgaW1wb3J0IFJlcXVlc3QsIHVybG9wZW4NCg0KR0lUSFVCX0FQSSA9ICJodHRwczovL2Fw
aS5naXRodWIuY29tL3JlcG9zL2dnbWwtb3JnL2xsYW1hLmNwcCINCkdJVEhVQl9SRUxFQVNFUyA9
IGYie0dJVEhVQl9BUEl9L3JlbGVhc2VzIg0KVVNFUl9BR0VOVCA9ICJsbG0tc3dpdGNoZXItbGxh
bWEtdXBkYXRlLzEuMCINCg0KX2pvYl9sb2NrID0gdGhyZWFkaW5nLlJMb2NrKCkNCl9qb2I6IGRp
Y3Rbc3RyLCBBbnldID0gew0KICAgICJzdGF0ZSI6ICJpZGxlIiwgICMgaWRsZSB8IHJ1bm5pbmcg
fCBvayB8IGVycm9yDQogICAgInRhZyI6ICIiLA0KICAgICJhc3NldCI6ICIiLA0KICAgICJiaW5h
cnkiOiAiIiwNCiAgICAibWVzc2FnZSI6ICIiLA0KICAgICJsb2ciOiAiIiwNCiAgICAic3RhcnRl
ZF9hdCI6IDAuMCwNCiAgICAiZmluaXNoZWRfYXQiOiAwLjAsDQp9DQoNCg0KZGVmIF9hcHBlbmRf
bG9nKGxpbmU6IHN0cikgLT4gTm9uZToNCiAgICB3aXRoIF9qb2JfbG9jazoNCiAgICAgICAgX2pv
YlsibG9nIl0gPSAoKF9qb2IuZ2V0KCJsb2ciKSBvciAiIikgKyBsaW5lLnJzdHJpcCgpICsgIlxu
IilbLTEwMF8wMDA6XQ0KICAgICAgICBfam9iWyJtZXNzYWdlIl0gPSBsaW5lLnN0cmlwKCkNCg0K
DQpkZWYgam9iX3B1YmxpYygpIC0+IGRpY3Rbc3RyLCBBbnldOg0KICAgIHdpdGggX2pvYl9sb2Nr
Og0KICAgICAgICByZXR1cm4gew0KICAgICAgICAgICAgInN0YXRlIjogX2pvYi5nZXQoInN0YXRl
Iikgb3IgImlkbGUiLA0KICAgICAgICAgICAgInRhZyI6IF9qb2IuZ2V0KCJ0YWciKSBvciAiIiwN
CiAgICAgICAgICAgICJhc3NldCI6IF9qb2IuZ2V0KCJhc3NldCIpIG9yICIiLA0KICAgICAgICAg
ICAgImJpbmFyeSI6IF9qb2IuZ2V0KCJiaW5hcnkiKSBvciAiIiwNCiAgICAgICAgICAgICJtZXNz
YWdlIjogX2pvYi5nZXQoIm1lc3NhZ2UiKSBvciAiIiwNCiAgICAgICAgICAgICJsb2ciOiBfam9i
LmdldCgibG9nIikgb3IgIiIsDQogICAgICAgICAgICAic3RhcnRlZF9hdCI6IF9qb2IuZ2V0KCJz
dGFydGVkX2F0Iikgb3IgMCwNCiAgICAgICAgICAgICJmaW5pc2hlZF9hdCI6IF9qb2IuZ2V0KCJm
aW5pc2hlZF9hdCIpIG9yIDAsDQogICAgICAgIH0NCg0KDQpkZWYgZGV0ZWN0X2Fzc2V0X2tleShv
dmVycmlkZTogc3RyID0gIiIpIC0+IHN0cjoNCiAgICByYXcgPSAob3ZlcnJpZGUgb3IgIiIpLnN0
cmlwKCkNCiAgICBpZiByYXc6DQogICAgICAgIHJldHVybiByYXcNCiAgICBzeXN0ZW0gPSBzeXMu
cGxhdGZvcm0NCiAgICBtYWNoaW5lID0gcGxhdGZvcm0ubWFjaGluZSgpLmxvd2VyKCkNCiAgICBp
ZiBzeXN0ZW0gPT0gImRhcndpbiI6DQogICAgICAgIGlmIG1hY2hpbmUgaW4gKCJhcm02NCIsICJh
YXJjaDY0Iik6DQogICAgICAgICAgICByZXR1cm4gIm1hY29zLWFybTY0Ig0KICAgICAgICByZXR1
cm4gIm1hY29zLXg2NCINCiAgICBpZiBzeXN0ZW0gPT0gIndpbjMyIjoNCiAgICAgICAgaWYgbWFj
aGluZSBpbiAoImFybTY0IiwgImFhcmNoNjQiKToNCiAgICAgICAgICAgIHJldHVybiAid2luLWNw
dS1hcm02NCINCiAgICAgICAgcmV0dXJuICJ3aW4tY3B1LXg2NCINCiAgICBpZiBtYWNoaW5lIGlu
ICgiYXJtNjQiLCAiYWFyY2g2NCIpOg0KICAgICAgICByZXR1cm4gInVidW50dS1hcm02NCINCiAg
ICByZXR1cm4gInVidW50dS14NjQiDQoNCg0KZGVmIGRlZmF1bHRfaW5zdGFsbF9kaXIoaGVyZTog
UGF0aCkgLT4gUGF0aDoNCiAgICBpZiBzeXMucGxhdGZvcm0gPT0gIndpbjMyIjoNCiAgICAgICAg
YmFzZSA9IG9zLmVudmlyb24uZ2V0KCJMT0NBTEFQUERBVEEiKSBvciBzdHIoUGF0aC5ob21lKCkg
LyAiQXBwRGF0YSIgLyAiTG9jYWwiKQ0KICAgICAgICByZXR1cm4gUGF0aChiYXNlKSAvICJsbGFt
YWNwcCIgLyAiYmluIg0KICAgICMgUHJlZmVyIHRoZSBleGlzdGluZyBNYWMgbGF5b3V0IHVzZWQg
YnkgdGhpcyBwcm9qZWN0IHdoZW4gcHJlc2VudC4NCiAgICBtYWNfZG9jcyA9IFBhdGguaG9tZSgp
IC8gIkRvY3VtZW50cyIgLyAibGxhbWFjcHAiIC8gImJpbiINCiAgICBpZiBtYWNfZG9jcy5wYXJl
bnQuZXhpc3RzKCk6DQogICAgICAgIHJldHVybiBtYWNfZG9jcw0KICAgIHJldHVybiBoZXJlIC8g
ImxsYW1hX2JpbiINCg0KDQpkZWYgcmVzb2x2ZV91cGRhdGVfc2V0dGluZ3MoY29uZmlnOiBkaWN0
W3N0ciwgQW55XSwgaGVyZTogUGF0aCkgLT4gZGljdFtzdHIsIEFueV06DQogICAgbGxhbWEgPSBj
b25maWcuZ2V0KCJsbGFtYSIpIGlmIGlzaW5zdGFuY2UoY29uZmlnLmdldCgibGxhbWEiKSwgZGlj
dCkgZWxzZSB7fQ0KICAgIHVwZGF0ZSA9IGxsYW1hLmdldCgidXBkYXRlIikgaWYgaXNpbnN0YW5j
ZShsbGFtYS5nZXQoInVwZGF0ZSIpLCBkaWN0KSBlbHNlIHt9DQogICAgZW5hYmxlZCA9IHVwZGF0
ZS5nZXQoImVuYWJsZWQiKQ0KICAgIGlmIGVuYWJsZWQgaXMgTm9uZToNCiAgICAgICAgZW5hYmxl
ZCA9IFRydWUNCiAgICBpbnN0YWxsX2RpciA9IHN0cih1cGRhdGUuZ2V0KCJpbnN0YWxsX2RpciIp
IG9yIGRlZmF1bHRfaW5zdGFsbF9kaXIoaGVyZSkpLnN0cmlwKCkNCiAgICBhc3NldCA9IGRldGVj
dF9hc3NldF9rZXkoc3RyKHVwZGF0ZS5nZXQoImFzc2V0Iikgb3IgIiIpKQ0KICAgIGtlZXBfdmVy
c2lvbnMgPSBpbnQodXBkYXRlLmdldCgia2VlcF92ZXJzaW9ucyIpIG9yIDMpDQogICAga2VlcF92
ZXJzaW9ucyA9IG1heCgxLCBtaW4oa2VlcF92ZXJzaW9ucywgMjApKQ0KICAgIHJldHVybiB7DQog
ICAgICAgICJlbmFibGVkIjogYm9vbChlbmFibGVkKSwNCiAgICAgICAgImluc3RhbGxfZGlyIjog
aW5zdGFsbF9kaXIsDQogICAgICAgICJhc3NldCI6IGFzc2V0LA0KICAgICAgICAia2VlcF92ZXJz
aW9ucyI6IGtlZXBfdmVyc2lvbnMsDQogICAgICAgICJjdXJyZW50X3BvaW50ZXIiOiBzdHIoUGF0
aChpbnN0YWxsX2RpcikgLyAiY3VycmVudCIpLA0KICAgIH0NCg0KDQpkZWYgX2h0dHBfanNvbih1
cmw6IHN0ciwgdGltZW91dDogaW50ID0gNjApIC0+IEFueToNCiAgICByZXEgPSBSZXF1ZXN0KHVy
bCwgaGVhZGVycz17IkFjY2VwdCI6ICJhcHBsaWNhdGlvbi92bmQuZ2l0aHViK2pzb24iLCAiVXNl
ci1BZ2VudCI6IFVTRVJfQUdFTlR9KQ0KICAgIHdpdGggdXJsb3BlbihyZXEsIHRpbWVvdXQ9dGlt
ZW91dCkgYXMgcmVzcDoNCiAgICAgICAgcmV0dXJuIGpzb24ubG9hZHMocmVzcC5yZWFkKCkuZGVj
b2RlKCJ1dGYtOCIpKQ0KDQoNCmRlZiBfaHR0cF9kb3dubG9hZCh1cmw6IHN0ciwgZGVzdDogUGF0
aCwgdGltZW91dDogaW50ID0gNjAwLCBvbl9wcm9ncmVzczogQ2FsbGFibGVbW2ludF0sIE5vbmVd
IHwgTm9uZSA9IE5vbmUpIC0+IE5vbmU6DQogICAgcmVxID0gUmVxdWVzdCh1cmwsIGhlYWRlcnM9
eyJVc2VyLUFnZW50IjogVVNFUl9BR0VOVH0pDQogICAgd2l0aCB1cmxvcGVuKHJlcSwgdGltZW91
dD10aW1lb3V0KSBhcyByZXNwLCBkZXN0Lm9wZW4oIndiIikgYXMgb3V0Og0KICAgICAgICB0b3Rh
bCA9IDANCiAgICAgICAgd2hpbGUgVHJ1ZToNCiAgICAgICAgICAgIGNodW5rID0gcmVzcC5yZWFk
KDEwMjQgKiAyNTYpDQogICAgICAgICAgICBpZiBub3QgY2h1bms6DQogICAgICAgICAgICAgICAg
YnJlYWsNCiAgICAgICAgICAgIG91dC53cml0ZShjaHVuaykNCiAgICAgICAgICAgIHRvdGFsICs9
IGxlbihjaHVuaykNCiAgICAgICAgICAgIGlmIG9uX3Byb2dyZXNzIGFuZCB0b3RhbCAlICg1ICog
MTAyNCAqIDEwMjQpIDwgbGVuKGNodW5rKToNCiAgICAgICAgICAgICAgICBvbl9wcm9ncmVzcyh0
b3RhbCkNCg0KDQpkZWYgbGlzdF9yZWxlYXNlcyhsaW1pdDogaW50ID0gMTUpIC0+IGxpc3RbZGlj
dFtzdHIsIEFueV1dOg0KICAgIGxpbWl0ID0gbWF4KDEsIG1pbihpbnQobGltaXQpLCAzMCkpDQog
ICAgZGF0YSA9IF9odHRwX2pzb24oZiJ7R0lUSFVCX1JFTEVBU0VTfT9wZXJfcGFnZT17bGltaXR9
IiwgdGltZW91dD00NSkNCiAgICBpZiBub3QgaXNpbnN0YW5jZShkYXRhLCBsaXN0KToNCiAgICAg
ICAgcmFpc2UgVmFsdWVFcnJvcigiVW5leHBlY3RlZCBHaXRIdWIgcmVsZWFzZXMgcmVzcG9uc2Ui
KQ0KICAgIG91dDogbGlzdFtkaWN0W3N0ciwgQW55XV0gPSBbXQ0KICAgIGZvciBpdGVtIGluIGRh
dGE6DQogICAgICAgIGlmIG5vdCBpc2luc3RhbmNlKGl0ZW0sIGRpY3QpOg0KICAgICAgICAgICAg
Y29udGludWUNCiAgICAgICAgdGFnID0gc3RyKGl0ZW0uZ2V0KCJ0YWdfbmFtZSIpIG9yICIiKS5z
dHJpcCgpDQogICAgICAgIGlmIG5vdCB0YWc6DQogICAgICAgICAgICBjb250aW51ZQ0KICAgICAg
ICBhc3NldHMgPSBbXQ0KICAgICAgICBmb3IgYXNzZXQgaW4gaXRlbS5nZXQoImFzc2V0cyIpIG9y
IFtdOg0KICAgICAgICAgICAgaWYgbm90IGlzaW5zdGFuY2UoYXNzZXQsIGRpY3QpOg0KICAgICAg
ICAgICAgICAgIGNvbnRpbnVlDQogICAgICAgICAgICBuYW1lID0gc3RyKGFzc2V0LmdldCgibmFt
ZSIpIG9yICIiKQ0KICAgICAgICAgICAgdXJsID0gc3RyKGFzc2V0LmdldCgiYnJvd3Nlcl9kb3du
bG9hZF91cmwiKSBvciAiIikNCiAgICAgICAgICAgIGlmIG5hbWUgYW5kIHVybDoNCiAgICAgICAg
ICAgICAgICBhc3NldHMuYXBwZW5kKHsibmFtZSI6IG5hbWUsICJ1cmwiOiB1cmwsICJzaXplIjog
aW50KGFzc2V0LmdldCgic2l6ZSIpIG9yIDApfSkNCiAgICAgICAgb3V0LmFwcGVuZCgNCiAgICAg
ICAgICAgIHsNCiAgICAgICAgICAgICAgICAidGFnIjogdGFnLA0KICAgICAgICAgICAgICAgICJu
YW1lIjogc3RyKGl0ZW0uZ2V0KCJuYW1lIikgb3IgdGFnKSwNCiAgICAgICAgICAgICAgICAicHVi
bGlzaGVkX2F0Ijogc3RyKGl0ZW0uZ2V0KCJwdWJsaXNoZWRfYXQiKSBvciAiIiksDQogICAgICAg
ICAgICAgICAgInByZXJlbGVhc2UiOiBib29sKGl0ZW0uZ2V0KCJwcmVyZWxlYXNlIikpLA0KICAg
ICAgICAgICAgICAgICJhc3NldHMiOiBhc3NldHMsDQogICAgICAgICAgICB9DQogICAgICAgICkN
CiAgICByZXR1cm4gb3V0DQoNCg0KZGVmIGZpbmRfYXNzZXQocmVsZWFzZTogZGljdFtzdHIsIEFu
eV0sIGFzc2V0X2tleTogc3RyKSAtPiBkaWN0W3N0ciwgc3RyXToNCiAgICB0YWcgPSByZWxlYXNl
WyJ0YWciXQ0KICAgIHByZWZpeCA9IGYibGxhbWEte3RhZ30tYmluLXthc3NldF9rZXl9Ig0KICAg
IGNhbmRpZGF0ZXMgPSBbXQ0KICAgIGZvciBhc3NldCBpbiByZWxlYXNlLmdldCgiYXNzZXRzIikg
b3IgW106DQogICAgICAgIG5hbWUgPSBhc3NldFsibmFtZSJdDQogICAgICAgIGlmIG5hbWUuc3Rh
cnRzd2l0aChwcmVmaXgpIGFuZCAobmFtZS5lbmRzd2l0aCgiLnppcCIpIG9yIG5hbWUuZW5kc3dp
dGgoIi50YXIuZ3oiKSk6DQogICAgICAgICAgICBjYW5kaWRhdGVzLmFwcGVuZChhc3NldCkNCiAg
ICBpZiBub3QgY2FuZGlkYXRlczoNCiAgICAgICAgIyBGYWxsIGJhY2sgdG8gc3Vic3RyaW5nIG1h
dGNoIGZvciBzbGlnaHRseSBkaWZmZXJlbnQgbmFtaW5nLg0KICAgICAgICBuZWVkbGUgPSBmImJp
bi17YXNzZXRfa2V5fSINCiAgICAgICAgZm9yIGFzc2V0IGluIHJlbGVhc2UuZ2V0KCJhc3NldHMi
KSBvciBbXToNCiAgICAgICAgICAgIG5hbWUgPSBhc3NldFsibmFtZSJdDQogICAgICAgICAgICBp
ZiBuZWVkbGUgaW4gbmFtZSBhbmQgbmFtZS5zdGFydHN3aXRoKCJsbGFtYS0iKSBhbmQgKG5hbWUu
ZW5kc3dpdGgoIi56aXAiKSBvciBuYW1lLmVuZHN3aXRoKCIudGFyLmd6IikpOg0KICAgICAgICAg
ICAgICAgIGNhbmRpZGF0ZXMuYXBwZW5kKGFzc2V0KQ0KICAgIGlmIG5vdCBjYW5kaWRhdGVzOg0K
ICAgICAgICBhdmFpbGFibGUgPSAiLCAiLmpvaW4oYVsibmFtZSJdIGZvciBhIGluIChyZWxlYXNl
LmdldCgiYXNzZXRzIikgb3IgW10pWzoxMl0pDQogICAgICAgIHJhaXNlIFZhbHVlRXJyb3IoZiJO
byBhc3NldCBtYXRjaGluZyAne2Fzc2V0X2tleX0nIGluIHt0YWd9LiBFeGFtcGxlczoge2F2YWls
YWJsZX0iKQ0KICAgICMgUHJlZmVyIGV4YWN0IHByZWZpeCBtYXRjaCBvcmRlciBhbHJlYWR5IGNv
bGxlY3RlZC4NCiAgICByZXR1cm4gY2FuZGlkYXRlc1swXQ0KDQoNCmRlZiBwcm9iZV9iaW5hcnlf
dmVyc2lvbihiaW5hcnk6IHN0cikgLT4gZGljdFtzdHIsIEFueV06DQogICAgYmluYXJ5ID0gKGJp
bmFyeSBvciAiIikuc3RyaXAoKQ0KICAgIHJlc3VsdDogZGljdFtzdHIsIEFueV0gPSB7ImJpbmFy
eSI6IGJpbmFyeSwgImV4aXN0cyI6IEZhbHNlLCAidmVyc2lvbiI6ICIiLCAiZXJyb3IiOiAiIn0N
CiAgICBpZiBub3QgYmluYXJ5Og0KICAgICAgICByZXN1bHRbImVycm9yIl0gPSAiTm8gbGxhbWEg
YmluYXJ5IGNvbmZpZ3VyZWQiDQogICAgICAgIHJldHVybiByZXN1bHQNCiAgICBwYXRoID0gUGF0
aChiaW5hcnkpLmV4cGFuZHVzZXIoKQ0KICAgIGlmIHBhdGguZXhpc3RzKCkgYW5kIHBhdGguaXNf
ZmlsZSgpOg0KICAgICAgICByZXN1bHRbImV4aXN0cyJdID0gVHJ1ZQ0KICAgICAgICBjbWQgPSBb
c3RyKHBhdGgpXQ0KICAgIGVsc2U6DQogICAgICAgICMgQmFyZSBjb21tYW5kIG5hbWUgb24gUEFU
SC4NCiAgICAgICAgY21kID0gW2JpbmFyeV0NCiAgICAgICAgcmVzdWx0WyJleGlzdHMiXSA9IHNo
dXRpbC53aGljaChiaW5hcnkpIGlzIG5vdCBOb25lDQogICAgaWYgbm90IHJlc3VsdFsiZXhpc3Rz
Il06DQogICAgICAgIHJlc3VsdFsiZXJyb3IiXSA9ICJCaW5hcnkgbm90IGZvdW5kIg0KICAgICAg
ICByZXR1cm4gcmVzdWx0DQogICAgdHJ5Og0KICAgICAgICBwcm9jID0gc3VicHJvY2Vzcy5ydW4o
DQogICAgICAgICAgICBbKmNtZCwgIi0tdmVyc2lvbiJdLA0KICAgICAgICAgICAgY2FwdHVyZV9v
dXRwdXQ9VHJ1ZSwNCiAgICAgICAgICAgIHRleHQ9VHJ1ZSwNCiAgICAgICAgICAgIHRpbWVvdXQ9
MTUsDQogICAgICAgICAgICBjaGVjaz1GYWxzZSwNCiAgICAgICAgKQ0KICAgICAgICB0ZXh0ID0g
KChwcm9jLnN0ZG91dCBvciAiIikgKyAocHJvYy5zdGRlcnIgb3IgIiIpKS5zdHJpcCgpDQogICAg
ICAgIHJlc3VsdFsidmVyc2lvbiJdID0gdGV4dC5zcGxpdGxpbmVzKClbMF0gaWYgdGV4dCBlbHNl
ICIiDQogICAgICAgIGlmIHByb2MucmV0dXJuY29kZSAhPSAwIGFuZCBub3QgcmVzdWx0WyJ2ZXJz
aW9uIl06DQogICAgICAgICAgICByZXN1bHRbImVycm9yIl0gPSBmIkV4aXQgY29kZSB7cHJvYy5y
ZXR1cm5jb2RlfSINCiAgICBleGNlcHQgRXhjZXB0aW9uIGFzIGV4YzoNCiAgICAgICAgcmVzdWx0
WyJlcnJvciJdID0gc3RyKGV4YykNCiAgICByZXR1cm4gcmVzdWx0DQoNCg0KZGVmIGN1cnJlbnRf
aW5zdGFsbGVkX2JpbmFyeShzZXR0aW5nczogZGljdFtzdHIsIEFueV0pIC0+IHN0cjoNCiAgICBw
b2ludGVyID0gUGF0aChzZXR0aW5nc1siY3VycmVudF9wb2ludGVyIl0pDQogICAgaWYgcG9pbnRl
ci5leGlzdHMoKToNCiAgICAgICAgIyBTeW1saW5rL2p1bmN0aW9uOiBmb2xsb3cgdG8gdGhlIHJl
YWwgYmluYXJ5Lg0KICAgICAgICBpZiBwb2ludGVyLmlzX3N5bWxpbmsoKToNCiAgICAgICAgICAg
IHRyeToNCiAgICAgICAgICAgICAgICB0YXJnZXQgPSBwb2ludGVyLnJlc29sdmUoc3RyaWN0PUZh
bHNlKQ0KICAgICAgICAgICAgICAgIGlmIHRhcmdldC5leGlzdHMoKSBhbmQgdGFyZ2V0LmlzX2Zp
bGUoKToNCiAgICAgICAgICAgICAgICAgICAgcmV0dXJuIHN0cih0YXJnZXQpDQogICAgICAgICAg
ICBleGNlcHQgT1NFcnJvcjoNCiAgICAgICAgICAgICAgICBwYXNzDQogICAgICAgICMgV2luZG93
cyB1c2VzIGEgcGxhaW4gdGV4dCBwb2ludGVyIGZpbGUgKHBhdGggdG8gdGhlIC5leGUpLg0KICAg
ICAgICAjIE11c3Qgbm90IHRyZWF0IHRoYXQgZmlsZSBpdHNlbGYgYXMgdGhlIGJpbmFyeSDigJQg
ZXhlY3V0aW5nIGl0DQogICAgICAgICMgcmFpc2VzIFdpbkVycm9yIDE5MyAoIm5vdCBhIHZhbGlk
IFdpbjMyIGFwcGxpY2F0aW9uIikuDQogICAgICAgIGlmIHBvaW50ZXIuaXNfZmlsZSgpOg0KICAg
ICAgICAgICAgdHJ5Og0KICAgICAgICAgICAgICAgIHBvaW50ZXJfdGV4dCA9IHBvaW50ZXIucmVh
ZF90ZXh0KGVuY29kaW5nPSJ1dGYtOCIpLnN0cmlwKCkNCiAgICAgICAgICAgICAgICBpZiBwb2lu
dGVyX3RleHQ6DQogICAgICAgICAgICAgICAgICAgIHRhcmdldCA9IFBhdGgocG9pbnRlcl90ZXh0
KS5leHBhbmR1c2VyKCkNCiAgICAgICAgICAgICAgICAgICAgaWYgdGFyZ2V0LmV4aXN0cygpIGFu
ZCB0YXJnZXQuaXNfZmlsZSgpOg0KICAgICAgICAgICAgICAgICAgICAgICAgcmV0dXJuIHN0cih0
YXJnZXQpDQogICAgICAgICAgICBleGNlcHQgT1NFcnJvcjoNCiAgICAgICAgICAgICAgICBwYXNz
DQogICAgaW5zdGFsbF9kaXIgPSBQYXRoKHNldHRpbmdzWyJpbnN0YWxsX2RpciJdKQ0KICAgIGlm
IG5vdCBpbnN0YWxsX2Rpci5leGlzdHMoKToNCiAgICAgICAgcmV0dXJuICIiDQogICAgIyBOZXdl
c3QgdmVyc2lvbiBmb2xkZXIgd2l0aCBsbGFtYS1zZXJ2ZXIuDQogICAgdmVyc2lvbnMgPSBzb3J0
ZWQoW2ZvbGRlciBmb3IgZm9sZGVyIGluIGluc3RhbGxfZGlyLml0ZXJkaXIoKSBpZiBmb2xkZXIu
aXNfZGlyKCldLCByZXZlcnNlPVRydWUpDQogICAgZXhlX25hbWVzID0gKCJsbGFtYS1zZXJ2ZXIu
ZXhlIiwgImxsYW1hLXNlcnZlciIpDQogICAgZm9yIGZvbGRlciBpbiB2ZXJzaW9uczoNCiAgICAg
ICAgZm9yIG5hbWUgaW4gZXhlX25hbWVzOg0KICAgICAgICAgICAgY2FuZGlkYXRlID0gZm9sZGVy
IC8gbmFtZQ0KICAgICAgICAgICAgaWYgY2FuZGlkYXRlLmV4aXN0cygpOg0KICAgICAgICAgICAg
ICAgIHJldHVybiBzdHIoY2FuZGlkYXRlKQ0KICAgICAgICAgICAgIyBTb21lIGFyY2hpdmVzIG5l
c3Qgb25lIGRpcmVjdG9yeS4NCiAgICAgICAgICAgIGZvciBjaGlsZCBpbiBmb2xkZXIuaXRlcmRp
cigpIGlmIGZvbGRlci5pc19kaXIoKSBlbHNlIFtdOg0KICAgICAgICAgICAgICAgIG5lc3RlZCA9
IGNoaWxkIC8gbmFtZQ0KICAgICAgICAgICAgICAgIGlmIG5lc3RlZC5leGlzdHMoKToNCiAgICAg
ICAgICAgICAgICAgICAgcmV0dXJuIHN0cihuZXN0ZWQpDQogICAgcmV0dXJuICIiDQoNCmRlZiBf
ZXh0cmFjdF9hcmNoaXZlKGFyY2hpdmU6IFBhdGgsIGRlc3Q6IFBhdGgpIC0+IE5vbmU6DQogICAg
ZGVzdC5ta2RpcihwYXJlbnRzPVRydWUsIGV4aXN0X29rPVRydWUpDQogICAgaWYgYXJjaGl2ZS5z
dWZmaXggPT0gIi56aXAiIG9yIGFyY2hpdmUubmFtZS5lbmRzd2l0aCgiLnppcCIpOg0KICAgICAg
ICB3aXRoIHppcGZpbGUuWmlwRmlsZShhcmNoaXZlLCAiciIpIGFzIHpmOg0KICAgICAgICAgICAg
emYuZXh0cmFjdGFsbChkZXN0KQ0KICAgICAgICByZXR1cm4NCiAgICBpZiBhcmNoaXZlLm5hbWUu
ZW5kc3dpdGgoIi50YXIuZ3oiKSBvciBhcmNoaXZlLnN1ZmZpeGVzWy0yOl0gPT0gWyIudGFyIiwg
Ii5neiJdOg0KICAgICAgICB3aXRoIHRhcmZpbGUub3BlbihhcmNoaXZlLCAicjpneiIpIGFzIHRm
Og0KICAgICAgICAgICAgdGYuZXh0cmFjdGFsbChkZXN0KQ0KICAgICAgICByZXR1cm4NCiAgICBy
YWlzZSBWYWx1ZUVycm9yKGYiVW5zdXBwb3J0ZWQgYXJjaGl2ZSBmb3JtYXQ6IHthcmNoaXZlLm5h
bWV9IikNCg0KDQpkZWYgX2ZpbmRfc2VydmVyX2JpbmFyeShyb290OiBQYXRoKSAtPiBQYXRoOg0K
ICAgIG5hbWVzID0geyJsbGFtYS1zZXJ2ZXIuZXhlIiwgImxsYW1hLXNlcnZlciJ9DQogICAgbWF0
Y2hlczogbGlzdFtQYXRoXSA9IFtdDQogICAgZm9yIHBhdGggaW4gcm9vdC5yZ2xvYigiKiIpOg0K
ICAgICAgICBpZiBwYXRoLmlzX2ZpbGUoKSBhbmQgcGF0aC5uYW1lIGluIG5hbWVzOg0KICAgICAg
ICAgICAgbWF0Y2hlcy5hcHBlbmQocGF0aCkNCiAgICBpZiBub3QgbWF0Y2hlczoNCiAgICAgICAg
cmFpc2UgVmFsdWVFcnJvcihmImxsYW1hLXNlcnZlciBub3QgZm91bmQgaW5zaWRlIGV4dHJhY3Rl
ZCBhcmNoaXZlIGF0IHtyb290fSIpDQogICAgIyBQcmVmZXIgc2hhbGxvd2VzdCBwYXRoLg0KICAg
IG1hdGNoZXMuc29ydChrZXk9bGFtYmRhIHA6IGxlbihwLnBhcnRzKSkNCiAgICByZXR1cm4gbWF0
Y2hlc1swXQ0KDQoNCmRlZiBfc2V0X2N1cnJlbnRfcG9pbnRlcihwb2ludGVyOiBQYXRoLCBiaW5h
cnk6IFBhdGgpIC0+IE5vbmU6DQogICAgcG9pbnRlci5wYXJlbnQubWtkaXIocGFyZW50cz1UcnVl
LCBleGlzdF9vaz1UcnVlKQ0KICAgIGlmIHN5cy5wbGF0Zm9ybSAhPSAid2luMzIiOg0KICAgICAg
ICBpZiBwb2ludGVyLmV4aXN0cygpIG9yIHBvaW50ZXIuaXNfc3ltbGluaygpOg0KICAgICAgICAg
ICAgcG9pbnRlci51bmxpbmsoKQ0KICAgICAgICBwb2ludGVyLnN5bWxpbmtfdG8oYmluYXJ5KQ0K
ICAgICAgICByZXR1cm4NCiAgICAjIFdpbmRvd3M6IHdyaXRlIGEgc21hbGwgcG9pbnRlciBmaWxl
IChzeW1saW5rcyBvZnRlbiBuZWVkIGFkbWluKS4NCiAgICBwb2ludGVyLndyaXRlX3RleHQoc3Ry
KGJpbmFyeSksIGVuY29kaW5nPSJ1dGYtOCIpDQoNCg0KZGVmIF9wcnVuZV9vbGRfdmVyc2lvbnMo
aW5zdGFsbF9kaXI6IFBhdGgsIGtlZXA6IGludCwgY3VycmVudF90YWc6IHN0cikgLT4gTm9uZToN
CiAgICBpZiBub3QgaW5zdGFsbF9kaXIuZXhpc3RzKCk6DQogICAgICAgIHJldHVybg0KICAgIGRp
cnMgPSBbcCBmb3IgcCBpbiBpbnN0YWxsX2Rpci5pdGVyZGlyKCkgaWYgcC5pc19kaXIoKV0NCiAg
ICBkaXJzLnNvcnQoa2V5PWxhbWJkYSBwOiBwLnN0YXQoKS5zdF9tdGltZSwgcmV2ZXJzZT1UcnVl
KQ0KICAgIGtlcHQgPSAwDQogICAgZm9yIGZvbGRlciBpbiBkaXJzOg0KICAgICAgICBpZiBmb2xk
ZXIubmFtZSA9PSBjdXJyZW50X3RhZyBvciBrZXB0IDwga2VlcDoNCiAgICAgICAgICAgIGtlcHQg
Kz0gMQ0KICAgICAgICAgICAgY29udGludWUNCiAgICAgICAgc2h1dGlsLnJtdHJlZShmb2xkZXIs
IGlnbm9yZV9lcnJvcnM9VHJ1ZSkNCg0KDQpkZWYgX2FjdGl2ZV9sbGFtYV9pbnN0YW5jZXMoaW5z
dGFuY2VzOiBkaWN0W3N0ciwgZGljdFtzdHIsIEFueV1dLCBsb2NrOiB0aHJlYWRpbmcuUkxvY2sp
IC0+IGxpc3Rbc3RyXToNCiAgICBhY3RpdmUgPSBbXQ0KICAgIHdpdGggbG9jazoNCiAgICAgICAg
Zm9yIGluc3QgaW4gaW5zdGFuY2VzLnZhbHVlcygpOg0KICAgICAgICAgICAgaWYgaW5zdC5nZXQo
ImJhY2tlbmQiKSAhPSAibGxhbWEuY3BwIjoNCiAgICAgICAgICAgICAgICBjb250aW51ZQ0KICAg
ICAgICAgICAgaWYgaW5zdC5nZXQoInN0YXRlIikgaW4gKCJzdGFydGluZyIsICJyZWFkeSIpOg0K
ICAgICAgICAgICAgICAgIGFjdGl2ZS5hcHBlbmQoc3RyKGluc3QuZ2V0KCJpZCIpKSkNCiAgICBy
ZXR1cm4gYWN0aXZlDQoNCg0KZGVmIHN0YXJ0X3VwZGF0ZV9qb2IoDQogICAgKiwNCiAgICB0YWc6
IHN0ciwNCiAgICBjb25maWc6IGRpY3Rbc3RyLCBBbnldLA0KICAgIGhlcmU6IFBhdGgsDQogICAg
aW5zdGFuY2VzOiBkaWN0W3N0ciwgZGljdFtzdHIsIEFueV1dLA0KICAgIGluc3RhbmNlc19sb2Nr
OiB0aHJlYWRpbmcuUkxvY2ssDQogICAgb25fYmluYXJ5X2luc3RhbGxlZDogQ2FsbGFibGVbW3N0
ciwgc3RyXSwgTm9uZV0gfCBOb25lID0gTm9uZSwNCikgLT4gZGljdFtzdHIsIEFueV06DQogICAg
c2V0dGluZ3MgPSByZXNvbHZlX3VwZGF0ZV9zZXR0aW5ncyhjb25maWcsIGhlcmUpDQogICAgaWYg
bm90IHNldHRpbmdzWyJlbmFibGVkIl06DQogICAgICAgIHJhaXNlIFZhbHVlRXJyb3IoImxsYW1h
LmNwcCB1cGRhdGVzIGFyZSBkaXNhYmxlZCBpbiBjb25maWciKQ0KDQogICAgYWN0aXZlID0gX2Fj
dGl2ZV9sbGFtYV9pbnN0YW5jZXMoaW5zdGFuY2VzLCBpbnN0YW5jZXNfbG9jaykNCiAgICBpZiBh
Y3RpdmU6DQogICAgICAgIHJhaXNlIFZhbHVlRXJyb3IoDQogICAgICAgICAgICAiU3RvcCBhbGwg
cnVubmluZyBsbGFtYS5jcHAgaW5zdGFuY2VzIGJlZm9yZSB1cGRhdGluZyAiDQogICAgICAgICAg
ICBmIihhY3RpdmU6IHsnLCAnLmpvaW4oYWN0aXZlKX0pIg0KICAgICAgICApDQoNCiAgICByZXF1
ZXN0ZWQgPSAodGFnIG9yICJsYXRlc3QiKS5zdHJpcCgpIG9yICJsYXRlc3QiDQoNCiAgICB3aXRo
IF9qb2JfbG9jazoNCiAgICAgICAgaWYgX2pvYi5nZXQoInN0YXRlIikgPT0gInJ1bm5pbmciOg0K
ICAgICAgICAgICAgcmFpc2UgUnVudGltZUVycm9yKCJBIGxsYW1hLmNwcCB1cGRhdGUgaXMgYWxy
ZWFkeSBydW5uaW5nIikNCiAgICAgICAgX2pvYi51cGRhdGUoDQogICAgICAgICAgICB7DQogICAg
ICAgICAgICAgICAgInN0YXRlIjogInJ1bm5pbmciLA0KICAgICAgICAgICAgICAgICJ0YWciOiBy
ZXF1ZXN0ZWQsDQogICAgICAgICAgICAgICAgImFzc2V0Ijogc2V0dGluZ3NbImFzc2V0Il0sDQog
ICAgICAgICAgICAgICAgImJpbmFyeSI6ICIiLA0KICAgICAgICAgICAgICAgICJtZXNzYWdlIjog
IlN0YXJ0aW5nIHVwZGF0ZSIsDQogICAgICAgICAgICAgICAgImxvZyI6ICIiLA0KICAgICAgICAg
ICAgICAgICJzdGFydGVkX2F0IjogdGltZS50aW1lKCksDQogICAgICAgICAgICAgICAgImZpbmlz
aGVkX2F0IjogMC4wLA0KICAgICAgICAgICAgfQ0KICAgICAgICApDQoNCiAgICBkZWYgd29ya2Vy
KCkgLT4gTm9uZToNCiAgICAgICAgYXJjaGl2ZTogUGF0aCB8IE5vbmUgPSBOb25lDQogICAgICAg
IGV4dHJhY3RfZGlyOiBQYXRoIHwgTm9uZSA9IE5vbmUNCiAgICAgICAgdHJ5Og0KICAgICAgICAg
ICAgX2FwcGVuZF9sb2coZiJSZXNvbHZpbmcgcmVsZWFzZSAne3JlcXVlc3RlZH0nIGZvciBhc3Nl
dCAne3NldHRpbmdzWydhc3NldCddfSciKQ0KICAgICAgICAgICAgcmVsZWFzZXMgPSBsaXN0X3Jl
bGVhc2VzKDIwKQ0KICAgICAgICAgICAgaWYgbm90IHJlbGVhc2VzOg0KICAgICAgICAgICAgICAg
IHJhaXNlIFZhbHVlRXJyb3IoIk5vIEdpdEh1YiByZWxlYXNlcyBmb3VuZCIpDQogICAgICAgICAg
ICBpZiByZXF1ZXN0ZWQubG93ZXIoKSA9PSAibGF0ZXN0IjoNCiAgICAgICAgICAgICAgICByZWxl
YXNlID0gcmVsZWFzZXNbMF0NCiAgICAgICAgICAgIGVsc2U6DQogICAgICAgICAgICAgICAgcmVs
ZWFzZSA9IG5leHQoKHIgZm9yIHIgaW4gcmVsZWFzZXMgaWYgclsidGFnIl0gPT0gcmVxdWVzdGVk
KSwgTm9uZSkNCiAgICAgICAgICAgICAgICBpZiByZWxlYXNlIGlzIE5vbmU6DQogICAgICAgICAg
ICAgICAgICAgICMgQWxzbyBhbGxvdyB3aXRob3V0IGZldGNoaW5nIGFsbCBpZiB0YWcgbG9va3Mg
dmFsaWQ6IHF1ZXJ5IHJlbGVhc2UgZW5kcG9pbnQuDQogICAgICAgICAgICAgICAgICAgIHRyeToN
CiAgICAgICAgICAgICAgICAgICAgICAgIGl0ZW0gPSBfaHR0cF9qc29uKGYie0dJVEhVQl9SRUxF
QVNFU30vdGFncy97cmVxdWVzdGVkfSIsIHRpbWVvdXQ9NDUpDQogICAgICAgICAgICAgICAgICAg
ICAgICBhc3NldHMgPSBbDQogICAgICAgICAgICAgICAgICAgICAgICAgICAgew0KICAgICAgICAg
ICAgICAgICAgICAgICAgICAgICAgICAibmFtZSI6IHN0cihhLmdldCgibmFtZSIpIG9yICIiKSwN
CiAgICAgICAgICAgICAgICAgICAgICAgICAgICAgICAgInVybCI6IHN0cihhLmdldCgiYnJvd3Nl
cl9kb3dubG9hZF91cmwiKSBvciAiIiksDQogICAgICAgICAgICAgICAgICAgICAgICAgICAgICAg
ICJzaXplIjogaW50KGEuZ2V0KCJzaXplIikgb3IgMCksDQogICAgICAgICAgICAgICAgICAgICAg
ICAgICAgfQ0KICAgICAgICAgICAgICAgICAgICAgICAgICAgIGZvciBhIGluIChpdGVtLmdldCgi
YXNzZXRzIikgb3IgW10pDQogICAgICAgICAgICAgICAgICAgICAgICAgICAgaWYgaXNpbnN0YW5j
ZShhLCBkaWN0KQ0KICAgICAgICAgICAgICAgICAgICAgICAgXQ0KICAgICAgICAgICAgICAgICAg
ICAgICAgcmVsZWFzZSA9IHsNCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAidGFnIjogc3Ry
KGl0ZW0uZ2V0KCJ0YWdfbmFtZSIpIG9yIHJlcXVlc3RlZCksDQogICAgICAgICAgICAgICAgICAg
ICAgICAgICAgIm5hbWUiOiBzdHIoaXRlbS5nZXQoIm5hbWUiKSBvciByZXF1ZXN0ZWQpLA0KICAg
ICAgICAgICAgICAgICAgICAgICAgICAgICJwdWJsaXNoZWRfYXQiOiBzdHIoaXRlbS5nZXQoInB1
Ymxpc2hlZF9hdCIpIG9yICIiKSwNCiAgICAgICAgICAgICAgICAgICAgICAgICAgICAicHJlcmVs
ZWFzZSI6IGJvb2woaXRlbS5nZXQoInByZXJlbGVhc2UiKSksDQogICAgICAgICAgICAgICAgICAg
ICAgICAgICAgImFzc2V0cyI6IGFzc2V0cywNCiAgICAgICAgICAgICAgICAgICAgICAgIH0NCiAg
ICAgICAgICAgICAgICAgICAgZXhjZXB0IEV4Y2VwdGlvbiBhcyBleGM6DQogICAgICAgICAgICAg
ICAgICAgICAgICByYWlzZSBWYWx1ZUVycm9yKGYiUmVsZWFzZSAne3JlcXVlc3RlZH0nIG5vdCBm
b3VuZCIpIGZyb20gZXhjDQogICAgICAgICAgICBhc3NlcnQgcmVsZWFzZSBpcyBub3QgTm9uZQ0K
ICAgICAgICAgICAgdGFnX25hbWUgPSByZWxlYXNlWyJ0YWciXQ0KICAgICAgICAgICAgYXNzZXQg
PSBmaW5kX2Fzc2V0KHJlbGVhc2UsIHNldHRpbmdzWyJhc3NldCJdKQ0KICAgICAgICAgICAgd2l0
aCBfam9iX2xvY2s6DQogICAgICAgICAgICAgICAgX2pvYlsidGFnIl0gPSB0YWdfbmFtZQ0KICAg
ICAgICAgICAgICAgIF9qb2JbImFzc2V0Il0gPSBhc3NldFsibmFtZSJdDQogICAgICAgICAgICBf
YXBwZW5kX2xvZyhmIlNlbGVjdGVkIHthc3NldFsnbmFtZSddfSAoe2Fzc2V0LmdldCgnc2l6ZScs
IDApfSBieXRlcykiKQ0KDQogICAgICAgICAgICBpbnN0YWxsX2RpciA9IFBhdGgoc2V0dGluZ3Nb
Imluc3RhbGxfZGlyIl0pLmV4cGFuZHVzZXIoKQ0KICAgICAgICAgICAgaW5zdGFsbF9kaXIubWtk
aXIocGFyZW50cz1UcnVlLCBleGlzdF9vaz1UcnVlKQ0KICAgICAgICAgICAgdmVyc2lvbl9kaXIg
PSBpbnN0YWxsX2RpciAvIHRhZ19uYW1lDQogICAgICAgICAgICBpZiB2ZXJzaW9uX2Rpci5leGlz
dHMoKToNCiAgICAgICAgICAgICAgICBfYXBwZW5kX2xvZyhmIlJlbW92aW5nIGV4aXN0aW5nIGZv
bGRlciB7dmVyc2lvbl9kaXJ9IikNCiAgICAgICAgICAgICAgICBzaHV0aWwucm10cmVlKHZlcnNp
b25fZGlyKQ0KICAgICAgICAgICAgdmVyc2lvbl9kaXIubWtkaXIocGFyZW50cz1UcnVlLCBleGlz
dF9vaz1UcnVlKQ0KDQogICAgICAgICAgICBhcmNoaXZlID0gaW5zdGFsbF9kaXIgLyBhc3NldFsi
bmFtZSJdDQogICAgICAgICAgICBpZiBhcmNoaXZlLmV4aXN0cygpOg0KICAgICAgICAgICAgICAg
IGFyY2hpdmUudW5saW5rKCkNCg0KICAgICAgICAgICAgZGVmIHByb2dyZXNzKG46IGludCkgLT4g
Tm9uZToNCiAgICAgICAgICAgICAgICBfYXBwZW5kX2xvZyhmIkRvd25sb2FkZWQge24gLy8gKDEw
MjQgKiAxMDI0KX0gTWlCLi4uIikNCg0KICAgICAgICAgICAgX2FwcGVuZF9sb2coZiJEb3dubG9h
ZGluZyB7YXNzZXRbJ3VybCddfSIpDQogICAgICAgICAgICBfaHR0cF9kb3dubG9hZChhc3NldFsi
dXJsIl0sIGFyY2hpdmUsIG9uX3Byb2dyZXNzPXByb2dyZXNzKQ0KICAgICAgICAgICAgX2FwcGVu
ZF9sb2coIkRvd25sb2FkIGNvbXBsZXRlOyBleHRyYWN0aW5nIikNCiAgICAgICAgICAgIGV4dHJh
Y3RfZGlyID0gdmVyc2lvbl9kaXIgLyAiX2V4dHJhY3QiDQogICAgICAgICAgICBleHRyYWN0X2Rp
ci5ta2RpcihwYXJlbnRzPVRydWUsIGV4aXN0X29rPVRydWUpDQogICAgICAgICAgICBfZXh0cmFj
dF9hcmNoaXZlKGFyY2hpdmUsIGV4dHJhY3RfZGlyKQ0KICAgICAgICAgICAgYmluYXJ5ID0gX2Zp
bmRfc2VydmVyX2JpbmFyeShleHRyYWN0X2RpcikNCiAgICAgICAgICAgICMgTW92ZSBleHRyYWN0
ZWQgdHJlZSBjb250ZW50cyB1cCBpbnRvIHZlcnNpb25fZGlyIGZvciBhIGNsZWFuIGxheW91dC4N
CiAgICAgICAgICAgICMgS2VlcCBiaW5hcnkgcGF0aCBzdGFibGUgdW5kZXIgdmVyc2lvbl9kaXIu
DQogICAgICAgICAgICBmaW5hbF9iaW5hcnkgPSB2ZXJzaW9uX2RpciAvIGJpbmFyeS5uYW1lDQog
ICAgICAgICAgICAjIElmIGV4dHJhY3QgY3JlYXRlZCBhIHNpbmdsZSB0b3AgZm9sZGVyLCBmbGF0
dGVuIG9uZSBsZXZlbCB3aGVuIGhlbHBmdWwuDQogICAgICAgICAgICB0b3BfZW50cmllcyA9IGxp
c3QoZXh0cmFjdF9kaXIuaXRlcmRpcigpKQ0KICAgICAgICAgICAgaWYgbGVuKHRvcF9lbnRyaWVz
KSA9PSAxIGFuZCB0b3BfZW50cmllc1swXS5pc19kaXIoKToNCiAgICAgICAgICAgICAgICBzcmNf
cm9vdCA9IHRvcF9lbnRyaWVzWzBdDQogICAgICAgICAgICBlbHNlOg0KICAgICAgICAgICAgICAg
IHNyY19yb290ID0gZXh0cmFjdF9kaXINCiAgICAgICAgICAgIGZvciBpdGVtIGluIHNyY19yb290
Lml0ZXJkaXIoKToNCiAgICAgICAgICAgICAgICB0YXJnZXQgPSB2ZXJzaW9uX2RpciAvIGl0ZW0u
bmFtZQ0KICAgICAgICAgICAgICAgIGlmIHRhcmdldC5leGlzdHMoKToNCiAgICAgICAgICAgICAg
ICAgICAgaWYgdGFyZ2V0LmlzX2RpcigpOg0KICAgICAgICAgICAgICAgICAgICAgICAgc2h1dGls
LnJtdHJlZSh0YXJnZXQpDQogICAgICAgICAgICAgICAgICAgIGVsc2U6DQogICAgICAgICAgICAg
ICAgICAgICAgICB0YXJnZXQudW5saW5rKCkNCiAgICAgICAgICAgICAgICBzaHV0aWwubW92ZShz
dHIoaXRlbSksIHN0cih0YXJnZXQpKQ0KICAgICAgICAgICAgc2h1dGlsLnJtdHJlZShleHRyYWN0
X2RpciwgaWdub3JlX2Vycm9ycz1UcnVlKQ0KICAgICAgICAgICAgZXh0cmFjdF9kaXIgPSBOb25l
DQogICAgICAgICAgICBpZiBub3QgZmluYWxfYmluYXJ5LmV4aXN0cygpOg0KICAgICAgICAgICAg
ICAgIGZpbmFsX2JpbmFyeSA9IF9maW5kX3NlcnZlcl9iaW5hcnkodmVyc2lvbl9kaXIpDQogICAg
ICAgICAgICBpZiBzeXMucGxhdGZvcm0gIT0gIndpbjMyIjoNCiAgICAgICAgICAgICAgICB0cnk6
DQogICAgICAgICAgICAgICAgICAgIGZpbmFsX2JpbmFyeS5jaG1vZChmaW5hbF9iaW5hcnkuc3Rh
dCgpLnN0X21vZGUgfCAwbzExMSkNCiAgICAgICAgICAgICAgICBleGNlcHQgT1NFcnJvcjoNCiAg
ICAgICAgICAgICAgICAgICAgcGFzcw0KDQogICAgICAgICAgICBfc2V0X2N1cnJlbnRfcG9pbnRl
cihQYXRoKHNldHRpbmdzWyJjdXJyZW50X3BvaW50ZXIiXSksIGZpbmFsX2JpbmFyeSkNCiAgICAg
ICAgICAgIF9wcnVuZV9vbGRfdmVyc2lvbnMoaW5zdGFsbF9kaXIsIHNldHRpbmdzWyJrZWVwX3Zl
cnNpb25zIl0sIHRhZ19uYW1lKQ0KICAgICAgICAgICAgaWYgYXJjaGl2ZS5leGlzdHMoKToNCiAg
ICAgICAgICAgICAgICBhcmNoaXZlLnVubGluaygpDQogICAgICAgICAgICBhcmNoaXZlID0gTm9u
ZQ0KDQogICAgICAgICAgICB2ZXJzaW9uX2luZm8gPSBwcm9iZV9iaW5hcnlfdmVyc2lvbihzdHIo
ZmluYWxfYmluYXJ5KSkNCiAgICAgICAgICAgIF9hcHBlbmRfbG9nKGYiSW5zdGFsbGVkIGJpbmFy
eToge2ZpbmFsX2JpbmFyeX0iKQ0KICAgICAgICAgICAgaWYgdmVyc2lvbl9pbmZvLmdldCgidmVy
c2lvbiIpOg0KICAgICAgICAgICAgICAgIF9hcHBlbmRfbG9nKGYiVmVyc2lvbjoge3ZlcnNpb25f
aW5mb1sndmVyc2lvbiddfSIpDQogICAgICAgICAgICBpZiBvbl9iaW5hcnlfaW5zdGFsbGVkOg0K
ICAgICAgICAgICAgICAgIG9uX2JpbmFyeV9pbnN0YWxsZWQoc3RyKGZpbmFsX2JpbmFyeSksIHRh
Z19uYW1lKQ0KDQogICAgICAgICAgICB3aXRoIF9qb2JfbG9jazoNCiAgICAgICAgICAgICAgICBf
am9iWyJzdGF0ZSJdID0gIm9rIg0KICAgICAgICAgICAgICAgIF9qb2JbImJpbmFyeSJdID0gc3Ry
KGZpbmFsX2JpbmFyeSkNCiAgICAgICAgICAgICAgICBfam9iWyJmaW5pc2hlZF9hdCJdID0gdGlt
ZS50aW1lKCkNCiAgICAgICAgICAgICAgICBfam9iWyJtZXNzYWdlIl0gPSBmIkluc3RhbGxlZCB7
dGFnX25hbWV9Ig0KICAgICAgICAgICAgX2FwcGVuZF9sb2coIlVwZGF0ZSBmaW5pc2hlZCBzdWNj
ZXNzZnVsbHkiKQ0KICAgICAgICBleGNlcHQgRXhjZXB0aW9uIGFzIGV4YzoNCiAgICAgICAgICAg
IF9hcHBlbmRfbG9nKGYiRVJST1I6IHtleGN9IikNCiAgICAgICAgICAgIHdpdGggX2pvYl9sb2Nr
Og0KICAgICAgICAgICAgICAgIF9qb2JbInN0YXRlIl0gPSAiZXJyb3IiDQogICAgICAgICAgICAg
ICAgX2pvYlsiZmluaXNoZWRfYXQiXSA9IHRpbWUudGltZSgpDQogICAgICAgICAgICAgICAgX2pv
YlsibWVzc2FnZSJdID0gc3RyKGV4YykNCiAgICAgICAgICAgIGlmIGV4dHJhY3RfZGlyIGFuZCBl
eHRyYWN0X2Rpci5leGlzdHMoKToNCiAgICAgICAgICAgICAgICBzaHV0aWwucm10cmVlKGV4dHJh
Y3RfZGlyLCBpZ25vcmVfZXJyb3JzPVRydWUpDQogICAgICAgICAgICBpZiBhcmNoaXZlIGFuZCBh
cmNoaXZlLmV4aXN0cygpOg0KICAgICAgICAgICAgICAgIHRyeToNCiAgICAgICAgICAgICAgICAg
ICAgYXJjaGl2ZS51bmxpbmsoKQ0KICAgICAgICAgICAgICAgIGV4Y2VwdCBPU0Vycm9yOg0KICAg
ICAgICAgICAgICAgICAgICBwYXNzDQoNCiAgICB0aHJlYWRpbmcuVGhyZWFkKHRhcmdldD13b3Jr
ZXIsIGRhZW1vbj1UcnVlKS5zdGFydCgpDQogICAgcmV0dXJuIGpvYl9wdWJsaWMoKQ0K
"""


def _bootstrap_llama_update_module() -> None:
    """Ensure llama_update.py exists for first-time / chicken-egg installs.

    Do not overwrite an existing file on every start — that silently undoes
    local or remote fixes that were not yet re-embedded into server.py.
    """
    target = HERE / "llama_update.py"
    if target.exists():
        return
    data = base64.b64decode(_LLAMA_UPDATE_B64.encode("ascii"))
    target.write_bytes(data)


_bootstrap_llama_update_module()
import llama_update


def write_text_file(path: Path, text: str, *, lf: bool = False) -> None:
    """Write text; lf=True forces Unix newlines (Path.write_text newline= needs 3.10+)."""
    data = text.replace("\r\n", "\n").replace("\r", "\n") if lf else text
    path.write_bytes(data.encode("utf-8"))

config: dict[str, Any] = {}
instances: dict[str, dict[str, Any]] = {}
instances_lock = threading.RLock()
_last_reattach_scan = 0.0
REATTACH_SCAN_INTERVAL_SEC = 5.0


def load_or_bootstrap_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        if CONFIG_EXAMPLE_PATH.exists():
            shutil.copy(CONFIG_EXAMPLE_PATH, CONFIG_PATH)
            print(f"Created {CONFIG_PATH}. Edit it, then start the server again.")
        else:
            print(f"Missing {CONFIG_EXAMPLE_PATH}. Cannot bootstrap config.")
        sys.exit(1)
    with CONFIG_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def json_response(handler: BaseHTTPRequestHandler, status: int, payload: Any) -> None:
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Access-Control-Allow-Origin", "*")
    handler.end_headers()
    handler.wfile.write(body)


def read_json_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length <= 0:
        return {}
    raw = handler.rfile.read(length)
    if not raw:
        return {}
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


MAX_LLAMA_UPLOAD_BYTES = 600 * 1024 * 1024


def handle_llama_install_upload(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    """Accept a raw archive body and install it (proxy download from another PC)."""
    parsed = urlparse(handler.path)
    qs = parse_qs(parsed.query)
    filename = (
        handler.headers.get("X-Llama-Filename")
        or (qs.get("filename") or [""])[0]
        or "upload.bin"
    ).strip()
    filename = Path(filename).name
    if not filename:
        raise ValueError("filename is required")
    lower = filename.lower()
    if not (lower.endswith(".zip") or lower.endswith(".tar.gz") or lower.endswith(".tgz")):
        raise ValueError("filename must be a .zip, .tar.gz, or .tgz archive")
    tag = (
        handler.headers.get("X-Llama-Tag")
        or (qs.get("tag") or [""])[0]
        or llama_update.tag_from_asset_filename(filename)
    ).strip()
    runtime = (
        handler.headers.get("X-Llama-Runtime")
        or (qs.get("runtime") or [""])[0]
        or ""
    ).strip().lower() in ("1", "true", "yes")
    asset_key = (
        handler.headers.get("X-Llama-Asset")
        or (qs.get("asset") or [""])[0]
        or ""
    ).strip()
    if asset_key:
        persist_llama_asset(asset_key)
    if not tag:
        raise ValueError("tag is required (or use a standard llama-TAG-bin-*.archive name)")

    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length <= 0:
        raise ValueError("Content-Length required for archive upload")
    if length > MAX_LLAMA_UPLOAD_BYTES:
        raise ValueError(f"Upload too large (max {MAX_LLAMA_UPLOAD_BYTES} bytes)")

    settings = llama_update.resolve_update_settings(config, HERE)
    install_dir = Path(settings["install_dir"]).expanduser()
    install_dir.mkdir(parents=True, exist_ok=True)
    dest = install_dir / filename
    if dest.exists():
        dest.unlink()
    remaining = length
    with dest.open("wb") as out:
        while remaining > 0:
            chunk = handler.rfile.read(min(256 * 1024, remaining))
            if not chunk:
                break
            out.write(chunk)
            remaining -= len(chunk)
    if remaining > 0:
        try:
            dest.unlink()
        except OSError:
            pass
        raise ValueError("Incomplete upload")

    if runtime:
        return llama_update.install_runtime_archive_now(dest, tag, config, HERE)

    def on_installed(binary: str, _tag: str) -> None:
        persist_llama_binary(binary)

    return llama_update.start_install_archive_job(
        archive_path=dest,
        tag=tag,
        asset_name=filename,
        config=config,
        here=HERE,
        instances=instances,
        instances_lock=instances_lock,
        on_binary_installed=on_installed,
    )


UPDATE_ALLOWED_FILES = frozenset(
    {
        "server.py",
        "llama_update.py",
        "start.sh",
        "start.bat",
        "config.example.json",
        "fake_llama_server.py",
        "smoke_test.py",
        "relaunch.sh",
        "relaunch.bat",
        "relaunch_helper.py",
    }
)
# Authenticated remote updates may also add plain companion files with these suffixes.
# This avoids chicken-egg failures when server.py gains a new helper module.
UPDATE_ALLOWED_SUFFIXES = frozenset({".py", ".sh", ".bat", ".json", ".md", ".txt"})
UPDATE_BLOCKED_FILES = frozenset({"config.json"})
UPDATE_MAX_FILE_BYTES = 2 * 1024 * 1024


def is_update_allowed_filename(name: str) -> bool:
    if not name or name in UPDATE_BLOCKED_FILES or name.startswith("."):
        return False
    if name in UPDATE_ALLOWED_FILES:
        return True
    return Path(name).suffix.lower() in UPDATE_ALLOWED_SUFFIXES


def configured_token() -> str:
    return (config.get("token") or "").strip()


def auth_ok(handler: BaseHTTPRequestHandler) -> bool:
    token = configured_token()
    if not token:
        return True
    header = handler.headers.get("Authorization", "")
    return header == f"Bearer {token}"


def update_auth_ok(handler: BaseHTTPRequestHandler) -> tuple[bool, int, str]:
    """Updates always require a non-empty shared token."""
    token = configured_token()
    if not token:
        return False, 403, "Update requires a non-empty token in config.json"
    header = handler.headers.get("Authorization", "")
    if header != f"Bearer {token}":
        return False, 401, "Unauthorized"
    return True, 200, ""


def parse_port(value: Any, field: str) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be an integer") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"{field} must be between 1 and 65535")
    return port


def optional_port(value: Any) -> int:
    """Return 0 when unused/blank; otherwise a valid TCP port."""
    if value is None:
        return 0
    text = str(value).strip()
    if text in ("", "0"):
        return 0
    return parse_port(text, "port")


def require_host(value: Any, field: str) -> str:
    host = str(value or "").strip()
    if not host:
        raise ValueError(f"{field} is required")
    return host


def health_host(host: str) -> str:
    if host in ("0.0.0.0", "::"):
        return "127.0.0.1"
    return host


def port_in_use(host: str, port: int) -> bool:
    check_host = health_host(host)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        try:
            return sock.connect_ex((check_host, port)) == 0
        except OSError:
            return False


def list_gguf_models(folder: str) -> list[str]:
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Model folder does not exist or is not a directory: {folder}")
    models: list[str] = []
    for path in root.rglob("*.gguf"):
        if path.is_file():
            models.append(path.relative_to(root).as_posix())
    models.sort(key=str.lower)
    return models


def resolve_model_path(folder: str, model: str) -> Path:
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Model folder does not exist or is not a directory: {folder}")
    candidate = (root / model).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise ValueError("Model path escapes the selected folder") from exc
    if not candidate.is_file():
        raise ValueError(f"Model file not found: {model}")
    if candidate.suffix.lower() != ".gguf":
        raise ValueError("Model must be a .gguf file")
    allowed = set(list_gguf_models(str(root)))
    rel = candidate.relative_to(root).as_posix()
    if rel not in allowed:
        raise ValueError("Model is not in the selected folder listing")
    return candidate


def browse_path(path: str) -> dict[str, Any]:
    path = (path or "").strip()
    # Clients on Windows may accidentally send backslashes for a Mac/Linux path.
    if path.startswith("\\") and not path.startswith("\\\\"):
        path = path.replace("\\", "/")
    if not path:
        if IS_WINDOWS:
            drives = []
            for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
                drive = f"{letter}:\\"
                if os.path.exists(drive):
                    drives.append(drive)
            return {"path": "", "parent": None, "directories": drives, "files": []}
        path = "/"

    current = Path(path).expanduser()
    if not current.exists() or not current.is_dir():
        raise ValueError(f"Path is not a readable directory: {path}")
    try:
        current = current.resolve(strict=False)
    except OSError:
        current = current.absolute()

    directories: list[str] = []
    files: list[str] = []
    try:
        entries = list(current.iterdir())
    except PermissionError as exc:
        raise ValueError(f"Permission denied: {current}") from exc
    except OSError as exc:
        raise ValueError(f"Cannot list directory {current}: {exc}") from exc

    for entry in sorted(entries, key=lambda p: p.name.lower()):
        try:
            if entry.is_dir():
                directories.append(entry.name)
            elif entry.is_file():
                files.append(entry.name)
        except OSError:
            # Skip protected or broken entries instead of failing the whole listing.
            continue

    parent = str(current.parent) if current.parent != current else None
    return {
        "path": str(current),
        "parent": parent,
        "directories": directories,
        "files": files,
    }


def inspect_port_process(port: int) -> dict[str, Any]:
    """Return OS process info for whatever is listening on TCP port (best-effort)."""
    if port < 1 or port > 65535:
        raise ValueError("port must be between 1 and 65535")

    result: dict[str, Any] = {
        "port": port,
        "pids": [],
        "processes": [],
        "lsof": "",
        "ps": "",
    }

    if IS_WINDOWS:
        try:
            net = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            result["netstat"] = (net.stdout or "")[-8000:]
            pids: list[int] = []
            needle = f":{port}"
            for line in (net.stdout or "").splitlines():
                if "LISTENING" not in line.upper():
                    continue
                parts = line.split()
                if len(parts) < 5:
                    continue
                local = parts[1]
                if local.endswith(needle) or local.endswith(f"]{needle}"):
                    try:
                        pids.append(int(parts[-1]))
                    except ValueError:
                        continue
            pids = sorted(set(pids))
            result["pids"] = pids
            for pid in pids:
                wmic = subprocess.run(
                    [
                        "wmic",
                        "process",
                        "where",
                        f"ProcessId={pid}",
                        "get",
                        "ProcessId,ExecutablePath,CommandLine",
                        "/FORMAT:LIST",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                result["processes"].append(
                    {
                        "pid": pid,
                        "raw": (wmic.stdout or wmic.stderr or "").strip(),
                    }
                )
        except Exception as exc:
            result["error"] = str(exc)
        return result

    # macOS / Linux
    try:
        lsof = subprocess.run(
            ["lsof", f"-iTCP:{port}", "-sTCP:LISTEN", "-n", "-P"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        result["lsof"] = ((lsof.stdout or "") + (lsof.stderr or "")).strip()
        pids: list[int] = []
        for line in (lsof.stdout or "").splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                try:
                    pids.append(int(parts[1]))
                except ValueError:
                    continue
        pids = sorted(set(pids))
        result["pids"] = pids

        for pid in pids:
            ps = subprocess.run(
                ["ps", "-ww", "-p", str(pid), "-o", "pid=,ppid=,user=,etime=,command="],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            line = (ps.stdout or "").strip()
            result["ps"] = ((result.get("ps") or "") + "\n" + line).strip()
            command = ""
            if line:
                # pid ppid user etime command...
                bits = line.split(None, 4)
                command = bits[4] if len(bits) >= 5 else line
            # Also try macOS argv via ps -o args
            args_ps = subprocess.run(
                ["ps", "-ww", "-p", str(pid), "-o", "args="],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            args = (args_ps.stdout or "").strip() or command
            cwd = ""
            try:
                cwd_ps = subprocess.run(
                    ["lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                for crow in (cwd_ps.stdout or "").splitlines():
                    if crow.startswith("n"):
                        cwd = crow[1:]
                        break
            except Exception:
                cwd = ""
            result["processes"].append(
                {
                    "pid": pid,
                    "command": command,
                    "args": args,
                    "cwd": cwd,
                    "raw_ps": line,
                }
            )
    except FileNotFoundError as exc:
        result["error"] = f"Required tool missing: {exc}"
    except Exception as exc:
        result["error"] = str(exc)
    return result


def pids_for_port(port: int) -> list[int]:
    """Best-effort PIDs using a TCP port (LISTEN or any state)."""
    if port < 1 or port > 65535:
        raise ValueError("port must be between 1 and 65535")
    pids: list[int] = []
    if IS_WINDOWS:
        info = inspect_port_process(port)
        return [int(p) for p in info.get("pids") or []]
    for args in (
        ["lsof", f"-tiTCP:{port}", "-sTCP:LISTEN"],
        ["lsof", f"-tiTCP:{port}"],
        ["lsof", "-ti", f":{port}"],
    ):
        try:
            out = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            for token in (out.stdout or "").split():
                try:
                    pids.append(int(token))
                except ValueError:
                    continue
        except Exception:
            continue
    return sorted(set(pids))


def _posix_port_diag(port: int) -> dict[str, str]:
    diag: dict[str, str] = {}
    commands = {
        "lsof_any": ["lsof", "-nP", f"-iTCP:{port}"],
        "lsof_listen": ["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"],
        "ps_llama": ["bash", "-lc", "ps aux | grep -i '[l]lama-server' || true"],
        "netstat": ["bash", "-lc", f"netstat -anv 2>/dev/null | grep '\\.{port} ' || true"],
    }
    for key, args in commands.items():
        try:
            out = subprocess.run(args, capture_output=True, text=True, timeout=10, check=False)
            diag[key] = ((out.stdout or "") + (out.stderr or "")).strip()[-4000:]
        except Exception as exc:
            diag[key] = str(exc)
    return diag


def kill_port_processes(port: int) -> dict[str, Any]:
    """Force-kill processes holding a TCP port. Used to clear stuck llama-server."""
    before = pids_for_port(port)
    killed: list[int] = []
    errors: list[str] = []
    notes: list[str] = []
    diag = {} if IS_WINDOWS else _posix_port_diag(port)
    # Parse PIDs from broader diagnostics if dedicated lookup was empty.
    if not before and not IS_WINDOWS:
        for line in (diag.get("lsof_any") or "").splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                try:
                    before.append(int(parts[1]))
                except ValueError:
                    continue
        for line in (diag.get("ps_llama") or "").splitlines():
            parts = line.split()
            # macOS: USER PID %CPU %MEM ... command
            if len(parts) >= 2 and parts[1].isdigit():
                before.append(int(parts[1]))
        before = sorted(set(before))
    # Zombie/stuck llama-server may ignore kill -9 until the parent is reaped.
    parents: list[int] = []
    if not IS_WINDOWS:
        for pid in list(before):
            try:
                pp = subprocess.run(
                    ["ps", "-o", "ppid=", "-p", str(pid)],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                ppid = int((pp.stdout or "").strip() or "0")
                if ppid > 1:
                    parents.append(ppid)
            except Exception:
                pass
    for pid in sorted(set(parents + before)):
        try:
            if IS_WINDOWS:
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/T", "/F"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
            else:
                subprocess.run(["kill", "-TERM", str(pid)], check=False)
                time.sleep(0.4)
                subprocess.run(["kill", "-9", str(pid)], check=False)
            killed.append(pid)
        except Exception as exc:
            errors.append(f"{pid}: {exc}")
    if not IS_WINDOWS:
        for pattern in ("llama-server", f"--port {port}", f"--port={port}"):
            try:
                subprocess.run(
                    ["pkill", "-9", "-f", pattern],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    check=False,
                )
                notes.append(f"pkill -9 -f {pattern}")
            except Exception as exc:
                errors.append(f"pkill {pattern}: {exc}")
    time.sleep(0.5)
    remaining = pids_for_port(port)
    listen_host = str((config or {}).get("listen_host") or "0.0.0.0")
    # Check localhost and raw LAN bind without rewriting 0.0.0.0 -> 127.0.0.1 only.
    still_open = False
    for host in ("127.0.0.1", listen_host, "192.168.178.120"):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.5)
            try:
                if sock.connect_ex((host, port)) == 0:
                    still_open = True
                    notes.append(f"still_open_via {host}")
            except OSError:
                pass
    if not IS_WINDOWS:
        diag_after = _posix_port_diag(port)
    else:
        diag_after = {}
    return {
        "ok": not remaining and not still_open,
        "port": port,
        "pids_before": before,
        "killed": killed,
        "pids_after": remaining,
        "port_still_open": still_open,
        "notes": notes,
        "errors": errors,
        "diag_before": diag,
        "diag_after": diag_after,
    }


def resolve_llama_binary(value: str) -> str:
    """Return a launchable llama.cpp binary path or PATH name."""
    raw = (value or "").strip()
    if not raw:
        raw = str((config.get("llama") or {}).get("binary") or "llama-server").strip()
    if not raw:
        raise ValueError("llama.cpp binary path is required")

    path = Path(raw).expanduser()
    looks_like_path = (
        "/" in raw
        or "\\" in raw
        or (len(raw) >= 2 and raw[1] == ":")
        or raw.startswith("~")
    )
    if looks_like_path:
        if not path.exists():
            raise ValueError(f"llama.cpp binary not found: {raw}")
        if not path.is_file():
            raise ValueError(f"llama.cpp binary is not a file: {raw}")
        return os.path.abspath(str(path))

    # Bare command name: prefer an absolute match on PATH when possible.
    found = shutil.which(raw)
    if found:
        return found
    return raw


def append_output(inst: dict[str, Any], chunk: str) -> None:
    if not chunk:
        return
    with inst["output_lock"]:
        buf: str = inst["output"]
        buf += chunk
        if len(buf) > OUTPUT_CAP:
            buf = buf[-OUTPUT_CAP:]
        inst["output"] = buf
        inst["output_cursor"] = len(buf)
    # Mirror to the console only when interactive. Writing into a full pipe
    # (for example a parent that captures stdout and never reads) would block
    # the reader thread and stall the child process.
    try:
        if sys.stdout.isatty():
            sys.stdout.write(chunk)
            sys.stdout.flush()
    except Exception:
        pass


def reader_thread(inst: dict[str, Any], stream) -> None:
    # On Windows, BufferedReader.read(n) can block until n bytes arrive.
    # os.read returns as soon as any data is available on the pipe.
    try:
        fd = stream.fileno()
    except Exception:
        fd = None
    try:
        while True:
            try:
                if fd is not None:
                    data = os.read(fd, 4096)
                else:
                    data = stream.read(4096)
            except OSError:
                break
            if not data:
                break
            if isinstance(data, bytes):
                text = data.decode("utf-8", errors="replace")
            else:
                text = data
            append_output(inst, text)
    except Exception as exc:
        append_output(inst, f"\n[output reader error] {exc}\n")
    finally:
        try:
            stream.close()
        except Exception:
            pass


def kill_process(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is not None:
        return
    try:
        if IS_WINDOWS:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def http_json(method: str, url: str, payload: dict[str, Any] | None = None, timeout: float = 10.0) -> Any:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers, method=method)
    with urlopen(req, timeout=timeout) as resp:
        body = resp.read()
        if not body:
            return None
        return json.loads(body.decode("utf-8"))


def wait_http_ok(url: str, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urlopen(url, timeout=2) as resp:
                if 200 <= resp.status < 300:
                    return True
        except Exception:
            pass
        time.sleep(0.5)
    return False


def instance_public(inst: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": inst["id"],
        "backend": inst["backend"],
        "model_folder": inst["model_folder"],
        "model": inst["model"],
        "llama_binary": inst.get("llama_binary") or "",
        "llm_host": inst["llm_host"],
        "llm_port": inst["llm_port"],
        "ollama_host": inst["ollama_host"],
        "ollama_port": inst["ollama_port"],
        "launch_args": inst["launch_args"],
        "state": inst["state"],
        "pid": inst["pid"],
        "reattached": bool(inst.get("reattached")),
        "error": inst["error"],
        "listen_host": inst["llm_host"] if inst["backend"] == "llama.cpp" else inst["ollama_host"],
        "listen_port": inst["llm_port"] if inst["backend"] == "llama.cpp" else inst["ollama_port"],
    }


def validate_instance_fields(body: dict[str, Any]) -> dict[str, Any]:
    backend = str(body.get("backend") or "").strip()
    if backend not in ("llama.cpp", "ollama"):
        raise ValueError("backend must be 'llama.cpp' or 'ollama'")
    model_folder = str(body.get("model_folder") or "").strip()
    if not model_folder:
        raise ValueError("model_folder is required")
    model = str(body.get("model") or "").strip()
    if not model:
        raise ValueError("model is required")
    resolve_model_path(model_folder, model)

    launch_args = str(body.get("launch_args") or "")
    llama_binary_raw = str(body.get("llama_binary") or "").strip()
    llama_binary = ""

    # Only the active backend's listen settings are required.
    if backend == "llama.cpp":
        llm_host = require_host(body.get("llm_host"), "llm_host")
        llm_port = parse_port(body.get("llm_port", 8080), "llm_port")
        ollama_host = str(body.get("ollama_host") or "").strip()
        ollama_port = optional_port(body.get("ollama_port"))
        llama_binary = resolve_llama_binary(llama_binary_raw)
    else:
        ollama_host = require_host(body.get("ollama_host"), "ollama_host")
        ollama_port = parse_port(body.get("ollama_port", 11434), "ollama_port")
        llm_host = str(body.get("llm_host") or "").strip()
        llm_port = optional_port(body.get("llm_port"))
        if llama_binary_raw:
            # Keep a saved path even when starting Ollama; validate only if it looks like a path.
            try:
                llama_binary = resolve_llama_binary(llama_binary_raw)
            except ValueError:
                llama_binary = llama_binary_raw

    listen_host = llm_host if backend == "llama.cpp" else ollama_host
    listen_port = llm_port if backend == "llama.cpp" else ollama_port
    control_port = int(config.get("listen_port", 8765))
    if listen_port == control_port:
        raise ValueError("Listen port cannot be the server control port")

    return {
        "backend": backend,
        "model_folder": str(Path(model_folder).expanduser().resolve()),
        "model": model,
        "llama_binary": llama_binary,
        "llm_host": llm_host,
        "llm_port": llm_port,
        "ollama_host": ollama_host,
        "ollama_port": ollama_port,
        "launch_args": launch_args,
        "listen_host": listen_host,
        "listen_port": listen_port,
    }


def assert_port_available(
    listen_host: str,
    listen_port: int,
    exclude_id: str | None = None,
    check_machine: bool = True,
) -> None:
    with instances_lock:
        for inst in instances.values():
            if exclude_id and inst["id"] == exclude_id:
                continue
            if inst["state"] in ("stopped", "error"):
                continue
            other_port = inst["llm_port"] if inst["backend"] == "llama.cpp" else inst["ollama_port"]
            if other_port == listen_port:
                raise ValueError(f"Port {listen_port} is already used by instance {inst['id']}")
    if check_machine and exclude_id is None and port_in_use(listen_host, listen_port):
        raise ValueError(f"Port {listen_port} is already in use on the machine")
    if check_machine and exclude_id is not None:
        # For restart, the excluded instance may still own the port until it is stopped.
        # Only reject when another process holds a *different* instance's conflicting port;
        # machine occupancy for the excluded instance is re-checked after stop.
        pass


def create_instance_record(fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": uuid.uuid4().hex[:12],
        "backend": fields["backend"],
        "model_folder": fields["model_folder"],
        "model": fields["model"],
        "llama_binary": fields.get("llama_binary") or "",
        "llm_host": fields["llm_host"],
        "llm_port": fields["llm_port"],
        "ollama_host": fields["ollama_host"],
        "ollama_port": fields["ollama_port"],
        "launch_args": fields["launch_args"],
        "state": "starting",
        "pid": None,
        "error": "",
        "ollama_model_name": "",
        "proc": None,
        "output": "",
        "output_cursor": 0,
        "output_lock": threading.Lock(),
        "op_lock": threading.Lock(),
        "busy": False,
    }


def start_process(cmd: list[str], env: dict[str, str] | None, inst: dict[str, Any]) -> subprocess.Popen:
    popen_kwargs: dict[str, Any] = {
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "stdin": subprocess.DEVNULL,
        "env": env,
        "bufsize": 0,
    }
    # On Windows, taskkill /T kills the process tree. Avoid CREATE_NEW_PROCESS_GROUP:
    # it can prevent stdout from reaching the parent pipe on some Python builds.
    if not IS_WINDOWS:
        popen_kwargs["start_new_session"] = True
    proc = subprocess.Popen(cmd, **popen_kwargs)
    inst["proc"] = proc
    inst["pid"] = proc.pid
    threading.Thread(target=reader_thread, args=(inst, proc.stdout), daemon=True).start()
    return proc


def resolve_binary_command(binary: str) -> list[str]:
    binary = str(binary or "").strip()
    if not binary:
        raise ValueError("Binary path is empty")
    path = Path(binary)
    if not path.is_absolute():
        path = Path(os.path.abspath(str(HERE / binary)))
    else:
        path = Path(os.path.abspath(str(path)))
    if path.suffix.lower() == ".py":
        return [sys.executable, "-u", str(path)]
    return [str(path) if path.exists() else binary]


def child_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    if extra:
        env.update(extra)
    return env


def run_llama_instance(inst: dict[str, Any]) -> None:
    binary = resolve_llama_binary(inst.get("llama_binary") or "")
    inst["llama_binary"] = binary
    model_path = resolve_model_path(inst["model_folder"], inst["model"])
    args = shlex.split(inst["launch_args"], posix=not IS_WINDOWS)
    cmd = [
        *resolve_binary_command(binary),
        "-m",
        str(model_path),
        "--host",
        inst["llm_host"],
        "--port",
        str(inst["llm_port"]),
        *args,
    ]
    append_output(inst, f"$ {' '.join(cmd)}\n")
    start_process(cmd, child_env(), inst)
    timeout = float(config.get("ready_timeout_sec", 120))
    url = f"http://{health_host(inst['llm_host'])}:{inst['llm_port']}/health"
    deadline = time.time() + timeout
    while time.time() < deadline:
        proc = inst.get("proc")
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"llama-server exited early with code {proc.returncode}")
        try:
            with urlopen(url, timeout=2) as resp:
                if 200 <= resp.status < 300:
                    # Confirm this process is still alive so we do not treat another
                    # listener on the same port as success.
                    if proc is not None and proc.poll() is not None:
                        raise RuntimeError(f"llama-server exited early with code {proc.returncode}")
                    time.sleep(0.3)
                    if proc is not None and proc.poll() is not None:
                        raise RuntimeError(
                            f"llama-server exited after health check with code {proc.returncode}"
                        )
                    inst["state"] = "ready"
                    inst["error"] = ""
                    persist_instances()
                    return
        except RuntimeError:
            raise
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for llama.cpp health at {url}")


def ollama_model_name(model: str) -> str:
    stem = Path(model).stem
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in stem).strip("-")
    return safe or "server-manager-model"


def run_ollama_instance(inst: dict[str, Any]) -> None:
    binary_cmd = resolve_binary_command(config.get("ollama", {}).get("binary") or "ollama")
    model_path = resolve_model_path(inst["model_folder"], inst["model"])
    host = f"{inst['ollama_host']}:{inst['ollama_port']}"
    base = f"http://{health_host(inst['ollama_host'])}:{inst['ollama_port']}"
    env = child_env({"OLLAMA_HOST": host})
    cmd = [*binary_cmd, "serve"]
    append_output(inst, f"$ OLLAMA_HOST={host} {' '.join(cmd)}\n")
    start_process(cmd, env, inst)

    timeout = float(config.get("ready_timeout_sec", 120))
    if not wait_http_ok(f"{base}/api/tags", timeout):
        proc = inst.get("proc")
        if proc is not None and proc.poll() is not None:
            raise RuntimeError(f"ollama serve exited early with code {proc.returncode}")
        raise TimeoutError(f"Timed out waiting for ollama at {base}")

    name = ollama_model_name(inst["model"])
    inst["ollama_model_name"] = name
    modelfile = f"FROM {model_path.as_posix()}\n"
    create = subprocess.run(
        [*binary_cmd, "create", name, "-f", "-"],
        input=modelfile.encode("utf-8"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        env=env,
        check=False,
    )
    out = create.stdout.decode("utf-8", errors="replace") if create.stdout else ""
    append_output(inst, out)
    if create.returncode != 0:
        raise RuntimeError(f"ollama create failed with code {create.returncode}")

    options: dict[str, Any] = {}
    launch = (inst["launch_args"] or "").strip()
    if launch:
        try:
            parsed = json.loads(launch)
            if isinstance(parsed, dict):
                options = parsed
            else:
                raise ValueError("launch_args for ollama must be a JSON object")
        except json.JSONDecodeError as exc:
            raise ValueError("launch_args for ollama must be valid JSON") from exc

    payload: dict[str, Any] = {
        "model": name,
        "keep_alive": -1,
        "prompt": "",
    }
    if options:
        payload["options"] = options
    http_json("POST", f"{base}/api/generate", payload, timeout=timeout)

    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            ps = http_json("GET", f"{base}/api/ps", timeout=5)
            models = (ps or {}).get("models") or []
            for item in models:
                if item.get("name", "").split(":")[0] == name or item.get("model", "").split(":")[0] == name:
                    inst["state"] = "ready"
                    inst["error"] = ""
                    persist_instances()
                    return
        except Exception:
            pass
        time.sleep(0.5)
    raise TimeoutError(f"Timed out waiting for ollama model {name} in /api/ps")


def pid_alive(pid: Any) -> bool:
    try:
        pid_i = int(pid or 0)
    except (TypeError, ValueError):
        return False
    if pid_i <= 0:
        return False
    if IS_WINDOWS:
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid_i}", "/NH"],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            return str(pid_i) in (proc.stdout or "")
        except Exception:
            return False
    try:
        os.kill(pid_i, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def kill_pid(pid: Any) -> None:
    try:
        pid_i = int(pid or 0)
    except (TypeError, ValueError):
        return
    if pid_i <= 0 or not pid_alive(pid_i):
        return
    try:
        if IS_WINDOWS:
            subprocess.run(
                ["taskkill", "/PID", str(pid_i), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            return
        try:
            os.killpg(pid_i, signal.SIGTERM)
        except ProcessLookupError:
            try:
                os.kill(pid_i, signal.SIGTERM)
            except ProcessLookupError:
                return
        deadline = time.time() + 3
        while time.time() < deadline and pid_alive(pid_i):
            time.sleep(0.1)
        if pid_alive(pid_i):
            try:
                os.killpg(pid_i, signal.SIGKILL)
            except ProcessLookupError:
                try:
                    os.kill(pid_i, signal.SIGKILL)
                except ProcessLookupError:
                    pass
    except Exception:
        try:
            os.kill(pid_i, signal.SIGKILL)
        except Exception:
            pass


def stop_instance_process(inst: dict[str, Any]) -> None:
    proc = inst.get("proc")
    if proc is not None:
        kill_process(proc)
    else:
        kill_pid(inst.get("pid"))
    inst["proc"] = None
    inst["pid"] = None


PERSIST_INSTANCE_KEYS = (
    "id",
    "backend",
    "model_folder",
    "model",
    "llama_binary",
    "llm_host",
    "llm_port",
    "ollama_host",
    "ollama_port",
    "launch_args",
    "state",
    "pid",
    "error",
    "ollama_model_name",
)


def persist_instances() -> None:
    """Remember running instances so a control-server restart can reattach."""
    with instances_lock:
        rows = []
        for inst in instances.values():
            if inst.get("state") == "stopped":
                continue
            rows.append({key: inst.get(key) for key in PERSIST_INSTANCE_KEYS})
    try:
        write_text_file(INSTANCES_PATH, json.dumps({"instances": rows}, indent=2) + "\n")
    except OSError:
        pass


def load_persisted_instances() -> list[dict[str, Any]]:
    if not INSTANCES_PATH.exists():
        return []
    try:
        data = json.loads(INSTANCES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    rows = data.get("instances") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def pid_command_line(pid: int) -> str:
    try:
        if IS_WINDOWS:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f'(Get-CimInstance Win32_Process -Filter "ProcessId={int(pid)}").CommandLine',
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            return (proc.stdout or "").strip()
        proc = subprocess.run(
            ["ps", "-ww", "-p", str(int(pid)), "-o", "args="],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        return (proc.stdout or "").strip()
    except Exception:
        return ""


def list_listening_endpoints() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    try:
        if IS_WINDOWS:
            proc = subprocess.run(
                ["netstat", "-ano", "-p", "TCP"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            for line in (proc.stdout or "").splitlines():
                if "LISTENING" not in line.upper():
                    continue
                parts = line.split()
                if len(parts) < 5:
                    continue
                local = parts[1]
                try:
                    pid = int(parts[-1])
                except ValueError:
                    continue
                if local.startswith("[") and "]:" in local:
                    host, port_s = local.rsplit("]:", 1)
                    host = host[1:]
                elif ":" in local:
                    host, port_s = local.rsplit(":", 1)
                else:
                    continue
                try:
                    port = int(port_s)
                except ValueError:
                    continue
                found.append({"host": host, "port": port, "pid": pid})
            return found
        proc = subprocess.run(
            ["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        for line in (proc.stdout or "").splitlines()[1:]:
            parts = line.split()
            if len(parts) < 9:
                continue
            try:
                pid = int(parts[1])
            except ValueError:
                continue
            name = parts[8]
            if ":" not in name:
                continue
            host, port_s = name.rsplit(":", 1)
            host = host.strip("[]")
            try:
                port = int(port_s)
            except ValueError:
                continue
            found.append({"host": host, "port": port, "pid": pid})
    except Exception:
        return found
    return found


def split_command(command: str) -> list[str]:
    command = (command or "").strip()
    if not command:
        return []
    try:
        parts = shlex.split(command, posix=not IS_WINDOWS)
    except ValueError:
        parts = command.split()
    cleaned: list[str] = []
    for part in parts:
        if len(part) >= 2 and part[0] == part[-1] and part[0] in ("'", '"'):
            part = part[1:-1]
        cleaned.append(part)
    return cleaned


def parse_llama_command(command: str) -> dict[str, Any] | None:
    parts = split_command(command)
    if not parts:
        return None
    joined = " ".join(parts).lower().replace("\\", "/")
    if "llama-server" not in joined and "fake_llama_server" not in joined:
        return None
    model = ""
    host = "127.0.0.1"
    port = 0
    binary = ""
    launch: list[str] = []
    i = 0
    while i < len(parts):
        token = parts[i]
        lower = token.lower().replace("\\", "/")
        if not binary and (
            lower.endswith("llama-server")
            or lower.endswith("llama-server.exe")
            or lower.endswith("fake_llama_server.py")
        ):
            binary = token
            i += 1
            continue
        if token in ("-m", "--model") and i + 1 < len(parts):
            model = parts[i + 1]
            i += 2
            continue
        if token == "--host" and i + 1 < len(parts):
            host = parts[i + 1]
            i += 2
            continue
        if token == "--port" and i + 1 < len(parts):
            try:
                port = int(parts[i + 1])
            except ValueError:
                port = 0
            i += 2
            continue
        if binary:
            launch.append(token)
        i += 1
    if not model or port <= 0:
        return None
    posix_absolute = model.startswith("/")
    windows_absolute = len(model) > 2 and model[1] == ":"
    if posix_absolute:
        model_folder, model_name = model.rsplit("/", 1)
    elif windows_absolute or Path(model).is_absolute():
        model_path = Path(model)
        model_folder = str(model_path.parent)
        model_name = model_path.name
    else:
        model_folder = ""
        model_name = model
    try:
        launch_args = shlex.join(launch)
    except AttributeError:
        launch_args = " ".join(launch)
    return {
        "backend": "llama.cpp",
        "model_folder": model_folder,
        "model": model_name,
        "llama_binary": binary,
        "llm_host": host,
        "llm_port": port,
        "ollama_host": "",
        "ollama_port": None,
        "launch_args": launch_args,
        "listen_host": host,
        "listen_port": port,
    }


def llama_health_ok(host: str, port: int) -> bool:
    url = f"http://{health_host(host)}:{port}/health"
    try:
        with urlopen(url, timeout=2) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def restore_instance_record(saved: dict[str, Any], pid: int) -> dict[str, Any]:
    fields = {
        "backend": str(saved.get("backend") or "llama.cpp"),
        "model_folder": str(saved.get("model_folder") or ""),
        "model": str(saved.get("model") or ""),
        "llama_binary": str(saved.get("llama_binary") or ""),
        "llm_host": str(saved.get("llm_host") or ""),
        "llm_port": saved.get("llm_port"),
        "ollama_host": str(saved.get("ollama_host") or ""),
        "ollama_port": saved.get("ollama_port"),
        "launch_args": str(saved.get("launch_args") or ""),
    }
    inst = create_instance_record(fields)
    saved_id = str(saved.get("id") or "").strip()
    if saved_id:
        inst["id"] = saved_id
    inst["pid"] = pid
    inst["proc"] = None
    inst["reattached"] = True
    inst["ollama_model_name"] = str(saved.get("ollama_model_name") or "")
    inst["busy"] = False
    healthy = False
    if inst["backend"] == "llama.cpp" and inst.get("llm_port"):
        healthy = llama_health_ok(str(inst.get("llm_host") or ""), int(inst["llm_port"]))
    elif inst["backend"] == "ollama" and inst.get("ollama_port"):
        try:
            http_json(
                "GET",
                f"http://{health_host(str(inst.get('ollama_host') or ''))}:{int(inst['ollama_port'])}/api/tags",
                timeout=2,
            )
            healthy = True
        except Exception:
            healthy = False
    inst["state"] = "ready" if healthy else "starting"
    inst["error"] = ""
    append_output(
        inst,
        f"[reattached] pid {pid}; earlier process output is unavailable after the control server restart\n",
    )
    return inst


def tracked_ports_and_pids() -> tuple[set[int], set[int]]:
    ports: set[int] = set()
    pids: set[int] = set()
    with instances_lock:
        for inst in instances.values():
            port = inst["llm_port"] if inst.get("backend") == "llama.cpp" else inst.get("ollama_port")
            try:
                if port:
                    ports.add(int(port))
            except (TypeError, ValueError):
                pass
            try:
                if inst.get("pid"):
                    pids.add(int(inst["pid"]))
            except (TypeError, ValueError):
                pass
    return ports, pids


def refresh_reattached_liveness() -> None:
    changed = False
    drop_ids: list[str] = []
    with instances_lock:
        for inst_id, inst in list(instances.items()):
            if inst.get("proc") is not None:
                proc = inst["proc"]
                if proc.poll() is not None and inst.get("state") in ("starting", "ready"):
                    inst["state"] = "error"
                    inst["error"] = f"Process exited with code {proc.returncode}"
                    inst["pid"] = None
                    changed = True
                continue
            pid = inst.get("pid")
            dead = (not pid) or (not pid_alive(pid))
            if inst.get("reattached") and dead:
                drop_ids.append(inst_id)
                changed = True
                continue
            if pid and not pid_alive(pid) and inst.get("state") in ("starting", "ready"):
                inst["state"] = "error"
                inst["error"] = "Reattached process is no longer running"
                inst["pid"] = None
                changed = True
        for inst_id in drop_ids:
            instances.pop(inst_id, None)
    if changed:
        persist_instances()


def reattach_instances(*, force: bool = False) -> int:
    """Adopt surviving llama/ollama processes after a control-server restart."""
    global _last_reattach_scan
    now = time.time()
    if not force and (now - _last_reattach_scan) < REATTACH_SCAN_INTERVAL_SEC:
        refresh_reattached_liveness()
        return 0
    _last_reattach_scan = now
    refresh_reattached_liveness()

    control_port = int(config.get("listen_port") or 8765)
    listeners = list_listening_endpoints()
    by_port: dict[int, list[dict[str, Any]]] = {}
    for item in listeners:
        by_port.setdefault(int(item["port"]), []).append(item)

    adopted = 0
    ports, pids = tracked_ports_and_pids()

    for saved in load_persisted_instances():
        backend = str(saved.get("backend") or "")
        port = saved.get("llm_port") if backend == "llama.cpp" else saved.get("ollama_port")
        try:
            port_i = int(port or 0)
        except (TypeError, ValueError):
            port_i = 0
        if port_i <= 0 or port_i == control_port or port_i in ports:
            continue
        candidates = by_port.get(port_i) or []
        pid = 0
        saved_pid = saved.get("pid")
        if saved_pid and pid_alive(saved_pid):
            pid = int(saved_pid)
        elif candidates:
            pid = int(candidates[0]["pid"])
        if not pid or not pid_alive(pid):
            continue
        inst = restore_instance_record(saved, pid)
        with instances_lock:
            if inst["id"] in instances or port_i in tracked_ports_and_pids()[0]:
                continue
            instances[inst["id"]] = inst
        ports.add(port_i)
        pids.add(pid)
        adopted += 1

    for item in listeners:
        port_i = int(item["port"])
        pid = int(item["pid"])
        if port_i == control_port or port_i in ports or pid in pids:
            continue
        command = pid_command_line(pid)
        parsed = parse_llama_command(command)
        if parsed is None:
            continue
        if int(parsed["llm_port"]) != port_i:
            # Prefer the listening port if the command line omitted or mismatched it.
            parsed["llm_port"] = port_i
            parsed["listen_port"] = port_i
        if not parsed.get("llm_host"):
            parsed["llm_host"] = item.get("host") or "127.0.0.1"
        inst = restore_instance_record(parsed, pid)
        with instances_lock:
            if port_i in tracked_ports_and_pids()[0]:
                continue
            instances[inst["id"]] = inst
        ports.add(port_i)
        pids.add(pid)
        adopted += 1

    if adopted:
        persist_instances()
        print(f"Reattached {adopted} running instance(s)")
    return adopted


def watch_reattached_instances() -> None:
    while True:
        try:
            reattach_instances(force=False)
        except Exception:
            traceback.print_exc()
        time.sleep(2)


def start_instance_worker(inst_id: str) -> None:
    with instances_lock:
        inst = instances.get(inst_id)
        if inst is None:
            return
    try:
        if inst["backend"] == "llama.cpp":
            run_llama_instance(inst)
        else:
            run_ollama_instance(inst)
    except Exception as exc:
        append_output(inst, f"\n[error] {exc}\n")
        stop_instance_process(inst)
        with instances_lock:
            if inst_id in instances:
                inst["state"] = "error"
                inst["error"] = str(exc)
                inst["busy"] = False
        persist_instances()
        return
    with instances_lock:
        if inst_id in instances:
            inst["busy"] = False
    persist_instances()


def apply_fields(inst: dict[str, Any], fields: dict[str, Any]) -> None:
    inst["backend"] = fields["backend"]
    inst["model_folder"] = fields["model_folder"]
    inst["model"] = fields["model"]
    inst["llama_binary"] = fields.get("llama_binary") or ""
    inst["llm_host"] = fields["llm_host"]
    inst["llm_port"] = fields["llm_port"]
    inst["ollama_host"] = fields["ollama_host"]
    inst["ollama_port"] = fields["ollama_port"]
    inst["launch_args"] = fields["launch_args"]


def handle_start(body: dict[str, Any]) -> dict[str, Any]:
    fields = validate_instance_fields(body)
    assert_port_available(fields["listen_host"], fields["listen_port"])
    inst = create_instance_record(fields)
    inst["busy"] = True
    with instances_lock:
        instances[inst["id"]] = inst
    persist_instances()
    threading.Thread(target=start_instance_worker, args=(inst["id"],), daemon=True).start()
    return instance_public(inst)


def handle_restart(inst_id: str, body: dict[str, Any]) -> dict[str, Any]:
    with instances_lock:
        inst = instances.get(inst_id)
        if inst is None:
            raise KeyError("Instance not found")
        if inst["busy"] or inst["state"] == "starting":
            raise RuntimeError("Instance is busy")
        fields = validate_instance_fields(body or {
            "backend": inst["backend"],
            "model_folder": inst["model_folder"],
            "model": inst["model"],
            "llama_binary": inst.get("llama_binary") or "",
            "llm_host": inst["llm_host"],
            "llm_port": inst["llm_port"],
            "ollama_host": inst["ollama_host"],
            "ollama_port": inst["ollama_port"],
            "launch_args": inst["launch_args"],
        })
        # Reserve the instance before stopping so the listen port can be reused.
        assert_port_available(fields["listen_host"], fields["listen_port"], exclude_id=inst_id)
        inst["busy"] = True
        inst["state"] = "starting"
        inst["error"] = ""
        apply_fields(inst, fields)

    stop_instance_process(inst)
    # Wait briefly for the OS to release the previous listen port.
    deadline = time.time() + 5
    while port_in_use(fields["listen_host"], fields["listen_port"]) and time.time() < deadline:
        time.sleep(0.2)
    if port_in_use(fields["listen_host"], fields["listen_port"]):
        with instances_lock:
            inst["state"] = "error"
            inst["error"] = f"Port {fields['listen_port']} is already in use on the machine"
            inst["busy"] = False
        raise ValueError(inst["error"])

    append_output(inst, "\n--- restart ---\n")
    threading.Thread(target=start_instance_worker, args=(inst_id,), daemon=True).start()
    return instance_public(inst)


def handle_stop(inst_id: str) -> dict[str, Any]:
    with instances_lock:
        inst = instances.get(inst_id)
        if inst is None:
            raise KeyError("Instance not found")
        if inst["busy"] or inst["state"] == "starting":
            raise RuntimeError("Instance is busy")
        inst["busy"] = True
    try:
        stop_instance_process(inst)
        append_output(inst, "\n--- stopped ---\n")
        with instances_lock:
            inst["state"] = "stopped"
            inst["error"] = ""
            inst["busy"] = False
            # Drop stopped instances from the registry so they leave the UI list.
            public = instance_public(inst)
            instances.pop(inst_id, None)
        persist_instances()
        return public
    except Exception:
        with instances_lock:
            # If stop failed after marking busy, release the lock flag when still present.
            if inst_id in instances:
                inst["busy"] = False
        raise


def get_output(inst_id: str, cursor: int) -> dict[str, Any]:
    with instances_lock:
        inst = instances.get(inst_id)
        if inst is None:
            raise KeyError("Instance not found")
    with inst["output_lock"]:
        buf: str = inst["output"]
        cursor = max(0, min(cursor, len(buf)))
        text = buf[cursor:]
        return {"text": text, "cursor": len(buf)}


def backup_path_for(target: Path) -> Path:
    return target.with_name(target.name + ".bak")


def restore_update_backups(targets: list[Path]) -> list[str]:
    restored: list[str] = []
    for target in targets:
        bak = backup_path_for(target)
        if not bak.exists():
            continue
        tmp = target.with_suffix(target.suffix + ".restore_tmp")
        tmp.write_bytes(bak.read_bytes())
        os.replace(tmp, target)
        restored.append(target.name)
    return restored


def preflight_new_server_code() -> None:
    """Compile/import-check the on-disk server package before restarting into it."""
    script = (
        "import importlib.util, py_compile, sys\n"
        "from pathlib import Path\n"
        "root = Path('.').resolve()\n"
        "skip = {'smoke_test.py', 'fake_llama_server.py', 'deploy_remote.py'}\n"
        "for path in sorted(root.glob('*.py')):\n"
        "    if path.name in skip or path.name.startswith('_'):\n"
        "        continue\n"
        "    py_compile.compile(str(path), doraise=True)\n"
        "spec = importlib.util.spec_from_file_location('server_preflight', 'server.py')\n"
        "if spec is None or spec.loader is None:\n"
        "    raise SystemExit('unable to load server.py spec')\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "print('PREFLIGHT_OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(HERE),
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if proc.returncode != 0 or "PREFLIGHT_OK" not in (proc.stdout or ""):
        detail = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
        raise ValueError(f"Preflight failed; refusing restart.\n{detail[-4000:]}")


def ensure_relaunch_scripts() -> Path:
    """Write thin platform wrappers that launch relaunch_helper.py."""
    helper = HERE / "relaunch_helper.py"
    if not helper.exists():
        raise FileNotFoundError("relaunch_helper.py is missing next to server.py")
    try:
        helper.chmod(helper.stat().st_mode | 0o111)
    except OSError:
        pass

    if IS_WINDOWS:
        bat = HERE / "relaunch.bat"
        write_text_file(
            bat,
            "\r\n".join(
                [
                    "@echo off",
                    'cd /d "%~dp0"',
                    f'"{sys.executable}" -u relaunch_helper.py',
                    "",
                ]
            ),
            lf=False,
        )
        return bat

    sh = HERE / "relaunch.sh"
    write_text_file(
        sh,
        "\n".join(
            [
                "#!/bin/sh",
                'cd "$(dirname "$0")" || exit 1',
                f"exec {shlex.quote(sys.executable)} -u relaunch_helper.py",
                "",
            ]
        ),
        lf=True,
    )
    try:
        sh.chmod(sh.stat().st_mode | 0o111)
    except OSError:
        pass
    return sh


# start.sh / start.bat loop on this code so the same terminal stays open.
RESTART_EXIT_CODE = 75
WRAPPER_ENV_NAMES = ("LLM_SERVER_MANAGER_WRAPPER", "LLM_SWITCHER_WRAPPER")


def start_wrapper_enabled() -> bool:
    """True when launched by start.sh/start.bat. Accept the old env name for Mac sessions."""
    return any((os.environ.get(name) or "").strip() == "1" for name in WRAPPER_ENV_NAMES)


def schedule_self_restart() -> None:
    """Exit so the start wrapper (or detached helper) can relaunch this process.

    Preferred path: started via start.sh / start.bat with LLM_SERVER_MANAGER_WRAPPER=1.
    Then we exit with RESTART_EXIT_CODE and the same terminal relaunches server.py.
    Fallback: detached relaunch_helper (no wrapper / service-style starts).
    """

    def _restart() -> None:
        time.sleep(0.3)
        log_path = HERE / "relaunch.log"
        wrapper = start_wrapper_enabled()
        try:
            with log_path.open("a", encoding="utf-8") as log:
                log.write(
                    f"\n--- relaunch requested at {time.strftime('%Y-%m-%d %H:%M:%S')} "
                    f"wrapper={wrapper} ---\n"
                )
        except OSError:
            pass

        if wrapper:
            print(
                "\nUpdate applied — exiting for start.sh/start.bat relaunch "
                f"(code {RESTART_EXIT_CODE}).\n",
                flush=True,
            )
            os._exit(RESTART_EXIT_CODE)

        # Fallback when not started through the wrapper (no terminal to reuse).
        try:
            helper = ensure_relaunch_scripts()
            if IS_WINDOWS:
                subprocess.Popen(
                    ["cmd.exe", "/c", "start", "", "cmd.exe", "/c", str(helper)],
                    cwd=str(HERE),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0,
                )
            else:
                subprocess.Popen(
                    ["/bin/sh", str(helper)],
                    cwd=str(HERE),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
            time.sleep(0.1)
        except Exception as exc:
            try:
                with log_path.open("a", encoding="utf-8") as log:
                    log.write(f"relaunch helper failed: {exc}\n")
            except OSError:
                pass
        finally:
            os._exit(0)

    threading.Thread(target=_restart, daemon=True).start()


def handle_update(body: dict[str, Any]) -> dict[str, Any]:
    files = body.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("files must be a non-empty object of filename -> text content")

    restart = bool(body.get("restart", True))
    skip_preflight = bool(body.get("skip_preflight", False))
    written: list[str] = []
    pending: list[tuple[Path, bytes]] = []

    for name, content in files.items():
        if not isinstance(name, str) or not name:
            raise ValueError("Invalid file name")
        name = name.replace("\\", "/").lstrip("/")
        if "/" in name or name in (".", "..") or name.startswith("."):
            raise ValueError(f"Only plain filenames in the server folder are allowed: {name}")
        if not is_update_allowed_filename(name):
            raise ValueError(f"File not allowed for remote update: {name}")
        if name == "config.json":
            raise ValueError("config.json cannot be updated remotely")
        if not isinstance(content, str):
            raise ValueError(f"Content for {name} must be a UTF-8 text string")
        raw = content.encode("utf-8")
        if name.endswith(".sh"):
            raw = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        if len(raw) > UPDATE_MAX_FILE_BYTES:
            raise ValueError(f"{name} exceeds {UPDATE_MAX_FILE_BYTES} bytes")
        target = (HERE / name).resolve()
        try:
            target.relative_to(HERE.resolve())
        except ValueError as exc:
            raise ValueError(f"Path escapes server folder: {name}") from exc
        pending.append((target, raw))

    # Backup current files, then write replacements.
    backed_up: list[str] = []
    for target, raw in pending:
        if target.exists() and target.is_file():
            bak = backup_path_for(target)
            bak.write_bytes(target.read_bytes())
            backed_up.append(target.name)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, target)
        written.append(target.name)

    preflight_ok = True
    preflight_error = ""
    if restart and not skip_preflight:
        try:
            preflight_new_server_code()
        except Exception as exc:
            preflight_ok = False
            preflight_error = str(exc)
            restored = restore_update_backups([t for t, _ in pending])
            raise ValueError(
                "Update rejected by preflight; previous files restored"
                + (f" ({', '.join(restored)})" if restored else "")
                + f".\n{preflight_error}"
            ) from exc

    # Refresh relaunch helpers onto disk before exiting into them.
    if restart:
        ensure_relaunch_scripts()

    result = {
        "ok": True,
        "written": written,
        "backed_up": backed_up,
        "preflight_ok": preflight_ok,
        "restart": restart,
        "message": "Files updated" + ("; restarting" if restart else ""),
    }
    if restart:
        schedule_self_restart()
    return result


def save_config() -> None:
    with CONFIG_PATH.open("w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
        f.write("\n")


def persist_llama_binary(binary: str) -> None:
    """Remember the newly installed llama-server path in config.json."""
    global config
    binary = (binary or "").strip()
    if not binary:
        return
    llama = config.get("llama")
    if not isinstance(llama, dict):
        llama = {}
        config["llama"] = llama
    llama["binary"] = binary
    try:
        save_config()
    except OSError as exc:
        raise RuntimeError(f"Installed binary but failed to update config.json: {exc}") from exc


def persist_llama_asset(asset: str) -> None:
    """Remember the selected llama.cpp package key in config.json."""
    global config
    asset = (asset or "").strip()
    if not asset:
        return
    llama = config.get("llama")
    if not isinstance(llama, dict):
        llama = {}
        config["llama"] = llama
    update = llama.get("update")
    if not isinstance(update, dict):
        update = {}
        llama["update"] = update
    update["asset"] = asset
    try:
        save_config()
    except OSError as exc:
        raise RuntimeError(f"Failed to persist llama.update.asset: {exc}") from exc


# Keys that may be changed via POST /api/config (token required).
CONFIG_PATCH_ALLOWED = frozenset({"ready_timeout_sec"})


def handle_config_patch(body: dict[str, Any]) -> dict[str, Any]:
    """Merge a small allowlisted set of settings into config.json + live config."""
    global config
    if not isinstance(body, dict) or not body:
        raise ValueError("body must be a non-empty object")
    unknown = sorted(set(body) - CONFIG_PATCH_ALLOWED)
    if unknown:
        raise ValueError(f"Unsupported config keys: {', '.join(unknown)}")
    updated: dict[str, Any] = {}
    if "ready_timeout_sec" in body:
        try:
            timeout = float(body["ready_timeout_sec"])
        except (TypeError, ValueError) as exc:
            raise ValueError("ready_timeout_sec must be a number") from exc
        if timeout < 30 or timeout > 3600:
            raise ValueError("ready_timeout_sec must be between 30 and 3600")
        config["ready_timeout_sec"] = timeout
        updated["ready_timeout_sec"] = timeout
    try:
        save_config()
    except OSError as exc:
        raise RuntimeError(f"Failed to write config.json: {exc}") from exc
    return {"ok": True, "updated": updated, "ready_timeout_sec": config.get("ready_timeout_sec")}


def llama_status_payload(binary_override: str = "") -> dict[str, Any]:
    settings = llama_update.resolve_update_settings(config, HERE)
    configured = str((config.get("llama") or {}).get("binary") or "").strip()
    installed = llama_update.current_installed_binary(settings)
    override = (binary_override or "").strip()
    # Prefer the caller's profile binary path when provided.
    probe_target = override or installed or configured
    version = llama_update.probe_binary_version(probe_target) if probe_target else {
        "binary": "",
        "exists": False,
        "version": "",
        "error": "No llama binary configured",
    }
    return {
        "enabled": settings["enabled"],
        "asset": settings["asset"],
        "install_dir": settings["install_dir"],
        "keep_versions": settings["keep_versions"],
        "configured_binary": configured,
        "installed_binary": installed,
        "probed_binary": probe_target,
        "version": version,
        "package_choices": llama_update.package_choices_for_asset(settings["asset"]),
        "job": llama_update.job_public(),
    }


def handle_llama_update(body: dict[str, Any]) -> dict[str, Any]:
    tag = str(body.get("tag") or "latest").strip() or "latest"
    asset = str(body.get("asset") or "").strip()
    if asset:
        persist_llama_asset(asset)

    def on_installed(binary: str, _tag: str) -> None:
        persist_llama_binary(binary)

    return llama_update.start_update_job(
        tag=tag,
        config=config,
        here=HERE,
        instances=instances,
        instances_lock=instances_lock,
        on_binary_installed=on_installed,
        asset_override=asset,
    )


class Handler(BaseHTTPRequestHandler):
    server_version = "LLMServerManager/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _unauthorized(self) -> None:
        json_response(self, 401, {"error": "Unauthorized"})

    def _handle_options(self) -> None:
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._handle_options()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        # Unauthenticated liveness probe for relaunch_helper / monitors.
        if path == "/api/health":
            json_response(
                self,
                200,
                {
                    "ok": True,
                    "server_build": "safe-update-15",
                    "start_wrapper": start_wrapper_enabled(),
                },
            )
            return

        if not auth_ok(self):
            self._unauthorized()
            return

        try:
            if path == "/api/instances":
                reattach_instances(force=False)
                with instances_lock:
                    payload = [
                        instance_public(i)
                        for i in instances.values()
                        if i.get("state") != "stopped"
                    ]
                json_response(self, 200, payload)
                return

            if path == "/api/browse":
                path_arg = (qs.get("path") or [""])[0]
                json_response(self, 200, browse_path(path_arg))
                return

            if path == "/api/models":
                folder = (qs.get("folder") or [""])[0]
                if not folder:
                    raise ValueError("folder query parameter is required")
                json_response(self, 200, {"folder": str(Path(folder).expanduser().resolve()), "models": list_gguf_models(folder)})
                return

            if path.startswith("/api/instances/") and path.endswith("/output"):
                inst_id = path[len("/api/instances/") : -len("/output")].strip("/")
                cursor_raw = (qs.get("cursor") or ["0"])[0]
                try:
                    cursor = int(cursor_raw)
                except ValueError as exc:
                    raise ValueError("cursor must be an integer") from exc
                json_response(self, 200, get_output(inst_id, cursor))
                return

            if path == "/api/defaults":
                ollama_base = (config.get("ollama") or {}).get("base_url") or "http://127.0.0.1:11434"
                parsed_base = urlparse(ollama_base)
                json_response(
                    self,
                    200,
                    {
                        "default_model_folder": config.get("default_model_folder") or "",
                        "default_llama_binary": (config.get("llama") or {}).get("binary") or "",
                        "ollama_host": parsed_base.hostname or "127.0.0.1",
                        "ollama_port": parsed_base.port or 11434,
                        "auth_required": bool(configured_token()),
                        "update_supported": True,
                        "update_allowed_files": sorted(UPDATE_ALLOWED_FILES),
                        "server_build": "safe-update-15",
                        "start_wrapper": start_wrapper_enabled(),
                        "ready_timeout_sec": float(config.get("ready_timeout_sec") or 120),
                        "llama_update": llama_status_payload(),
                    },
                )
                return

            if path == "/api/process":
                port_raw = (qs.get("port") or [""])[0]
                if not port_raw:
                    raise ValueError("port query parameter is required")
                try:
                    port = int(port_raw)
                except ValueError as exc:
                    raise ValueError("port must be an integer") from exc
                json_response(self, 200, inspect_port_process(port))
                return

            if path == "/api/llama/status":
                binary_override = (qs.get("binary") or [""])[0]
                json_response(self, 200, llama_status_payload(binary_override))
                return

            if path == "/api/llama/releases":
                limit_raw = (qs.get("limit") or ["15"])[0]
                try:
                    limit = int(limit_raw)
                except ValueError as exc:
                    raise ValueError("limit must be an integer") from exc
                settings = llama_update.resolve_update_settings(config, HERE)
                asset_override = (qs.get("asset") or [""])[0].strip()
                asset_key = asset_override or settings["asset"]
                releases = llama_update.list_releases(limit)
                json_response(
                    self,
                    200,
                    {
                        "asset": asset_key,
                        "install_dir": settings["install_dir"],
                        "package_choices": llama_update.package_choices_for_asset(asset_key),
                        "releases": [
                            {
                                "tag": r["tag"],
                                "name": r["name"],
                                "published_at": r["published_at"],
                                "prerelease": r["prerelease"],
                                "has_matching_asset": llama_update.release_has_binary_asset(r, asset_key),
                            }
                            for r in releases
                        ],
                    },
                )
                return

            if path == "/api/llama/update/status":
                json_response(self, 200, llama_update.job_public())
                return

            json_response(self, 404, {"error": "Not found"})
        except KeyError as exc:
            json_response(self, 404, {"error": str(exc)})
        except ValueError as exc:
            json_response(self, 400, {"error": str(exc)})
        except Exception as exc:
            traceback.print_exc()
            json_response(self, 500, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"

        # Raw archive upload (not JSON) for proxy installs from another PC.
        if path == "/api/llama/install":
            try:
                if not auth_ok(self):
                    self._unauthorized()
                    return
                result = handle_llama_install_upload(self)
                status = 200 if result.get("ok") and not result.get("state") else 202
                json_response(self, status, result)
            except KeyError as exc:
                json_response(self, 404, {"error": str(exc)})
            except RuntimeError as exc:
                if "busy" in str(exc).lower() or "already running" in str(exc).lower():
                    json_response(self, 409, {"error": str(exc)})
                else:
                    json_response(self, 400, {"error": str(exc)})
            except ValueError as exc:
                json_response(self, 400, {"error": str(exc)})
            except Exception as exc:
                traceback.print_exc()
                json_response(self, 500, {"error": str(exc)})
            return

        try:
            body = read_json_body(self)
        except Exception as exc:
            json_response(self, 400, {"error": f"Invalid JSON: {exc}"})
            return

        try:
            if path == "/api/update":
                ok, status, message = update_auth_ok(self)
                if not ok:
                    json_response(self, status, {"error": message})
                    return
                result = handle_update(body)
                json_response(self, 200, result)
                return

            if not auth_ok(self):
                self._unauthorized()
                return

            if path == "/api/instances":
                result = handle_start(body)
                json_response(self, 202, result)
                return

            if path.startswith("/api/instances/") and path.endswith("/restart"):
                inst_id = path[len("/api/instances/") : -len("/restart")].strip("/")
                result = handle_restart(inst_id, body)
                json_response(self, 202, result)
                return

            if path.startswith("/api/instances/") and path.endswith("/stop"):
                inst_id = path[len("/api/instances/") : -len("/stop")].strip("/")
                result = handle_stop(inst_id)
                json_response(self, 200, result)
                return

            if path == "/api/llama/update":
                result = handle_llama_update(body)
                json_response(self, 202, result)
                return

            if path == "/api/config":
                result = handle_config_patch(body)
                json_response(self, 200, result)
                return

            if path == "/api/process/kill":
                port_raw = body.get("port")
                try:
                    port = int(port_raw)
                except (TypeError, ValueError) as exc:
                    raise ValueError("port must be an integer") from exc
                result = kill_port_processes(port)
                json_response(self, 200, result)
                return

            json_response(self, 404, {"error": "Not found"})
        except KeyError as exc:
            json_response(self, 404, {"error": str(exc)})
        except RuntimeError as exc:
            if "busy" in str(exc).lower() or "already running" in str(exc).lower():
                json_response(self, 409, {"error": str(exc)})
            else:
                json_response(self, 400, {"error": str(exc)})
        except ValueError as exc:
            json_response(self, 400, {"error": str(exc)})
        except Exception as exc:
            traceback.print_exc()
            json_response(self, 500, {"error": str(exc)})


def main() -> None:
    global config
    config = load_or_bootstrap_config()
    host = config.get("listen_host") or "0.0.0.0"
    port = int(config.get("listen_port") or 8765)
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"LLM Server Manager listening on http://{host}:{port}")
    if configured_token():
        print("Auth: enabled (token set in config.json)")
    else:
        print("Auth: disabled (set token in config.json to require Authorization)")
    print("Remote update: POST /api/update (token required)")
    reattach_instances(force=True)
    threading.Thread(target=watch_reattached_instances, daemon=True).start()
    if start_wrapper_enabled():
        print("Start wrapper: enabled (same terminal will relaunch after updates)")
    else:
        print("Start wrapper: missing — prefer start.sh / start.bat so updates keep this window")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        with instances_lock:
            for inst in list(instances.values()):
                stop_instance_process(inst)
        httpd.server_close()


if __name__ == "__main__":
    main()
