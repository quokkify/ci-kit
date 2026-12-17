import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { SaxesParser } from "saxes";
import { expatNameChar } from "../dist/xml-names.js";

test("both XML name positions match pyexpat for every non-ASCII scalar", () => {
  // One interpreter produces a two-bit oracle per code point. Probe attributes
  // independently of the generator, which uses element names.
  const oracle = execFileSync("python3", ["-c", `
import pyexpat
import sys

allowed = bytearray(0x110000)
for cp in range(128, len(allowed)):
    if 0xd800 <= cp <= 0xdfff:
        continue
    for bit, prefix in ((1, ""), (2, "a")):
        try:
            pyexpat.ParserCreate(namespace_separator="}").Parse(f'<x {prefix}{chr(cp)}=""/>', True)
            allowed[cp] |= bit
        except pyexpat.ExpatError:
            pass
sys.stdout.buffer.write(allowed)
`], { maxBuffer: 0x120000 });
  assert.equal(oracle.length, 0x110000);
  const parser = new SaxesParser({ xmlns: true });
  parser.write("<root>");
  let checked = 0;
  for (let cp = 128; cp < oracle.length; cp++) {
    if (cp >= 0xd800 && cp <= 0xdfff) continue;
    const mask = Number(expatNameChar(cp, true)) + 2 * Number(expatNameChar(cp, false));
    if (mask !== oracle[cp]) assert.fail("name mismatch at U+" + cp.toString(16));
    // An event-time check can only restrict what Saxes already accepts.
    if (mask & 1) parser.write("<" + String.fromCodePoint(cp) + "/>");
    if (mask & 2) parser.write("<a" + String.fromCodePoint(cp) + "/>");
    checked++;
  }
  parser.write("</root>").close();
  assert.equal(checked, 0x110000 - 0x800 - 128);
});
