# Third-party licenses

This file covers vendored third-party code used by the qg-boundless skill. It does
not declare a license for the skill itself.

## mckg-build

`scripts/jar_source.py` (the jar scanner, shared with the qg-questlog skill) is a vendored fork of
[Goldferret/mckg-build](https://github.com/Goldferret/mckg-build) at commit
`9f8dfef6d38e13ed4116d804a4bbf1227c6af34f`. The recipe, tag and loot extractors
(and other code marked as vendored from mckg-build in that file) are derived
from that project; local quest-authoring additions are marked `[pack_graph]`.
Any other scanner code derived from mckg-build in this skill is covered by the
same license.

Upstream is distributed under the MIT license, reproduced in full below.

---

MIT License

Copyright (c) 2025 Gabriel Ferrer

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
