import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import test from "node:test";
import { SaxesParser, checkName, expatNameChar } from "../dist/xml-names.js";

for (const [encoding, limit] of [
  ["utf-8", 0x110000], ["iso-8859-1", 256], ["utf-16le", 65536], ["utf-16be", 65536],
]) {
  test(`both XML name positions match pyexpat for ${encoding} bytes`, () => {
    // Probe attributes independently of the generator, which uses elements.
    const oracle = execFileSync("python3", ["-c", `
import pyexpat
import sys

encoding = sys.argv[1]
allowed = bytearray(int(sys.argv[2]))
header = f'<?xml version="1.0" encoding="{encoding}"?>'
for cp in range(128, len(allowed)):
    if 0xd800 <= cp <= 0xdfff:
        continue
    for bit, prefix in ((1, ""), (2, "a")):
        try:
            raw = f'{header}<x {prefix}{chr(cp)}=""/>'.encode(encoding)
            pyexpat.ParserCreate(namespace_separator="}").Parse(raw, True)
            allowed[cp] |= bit
        except pyexpat.ExpatError:
            pass
sys.stdout.buffer.write(allowed)
`, encoding, String(limit)], { maxBuffer: 0x120000 });
    assert.equal(oracle.length, limit);
    const parser = new SaxesParser({ xmlns: true });
    parser.on("opentag", tag => checkName(tag.name, encoding));
    parser.write("<root>");
    let checked = 0;
    for (let cp = 128; cp < limit; cp++) {
      if (cp >= 0xd800 && cp <= 0xdfff) continue;
      const mask = Number(expatNameChar(cp, true, encoding)) + 2 * Number(expatNameChar(cp, false, encoding));
      if (mask !== oracle[cp]) assert.fail("name mismatch at U+" + cp.toString(16));
      // Exercise the same bundled Saxes predicates as the collector.
      if (mask & 1) parser.write("<" + String.fromCodePoint(cp) + "/>");
      if (mask & 2) parser.write("<a" + String.fromCodePoint(cp) + "/>");
      checked++;
    }
    parser.write("</root>").close();
    assert.equal(checked, limit - (limit > 0xd800 ? 0x800 : 0) - 128);
  });
}
