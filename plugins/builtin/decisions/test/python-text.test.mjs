import assert from "node:assert/strict";
import test from "node:test";
import { SPACE, length, repr, strip, words } from "../dist/python-text.js";

test("SPACE holds exactly the characters of Python's str.isspace", () => {
  const space = new RegExp(`^${SPACE}$`, "u");
  const found = [];
  for (let code = 0; code <= 0x10ffff; code++) if (space.test(String.fromCodePoint(code))) found.push(code);
  assert.deepEqual(found, [
    0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x1c, 0x1d, 0x1e, 0x1f, 0x20, 0x85, 0xa0, 0x1680,
    0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007, 0x2008, 0x2009, 0x200a,
    0x2028, 0x2029, 0x202f, 0x205f, 0x3000,
  ]);
});

test("words splits like str.split()", () => {
  assert.deepEqual(words("\u001ca\u0085b\ufeff "), ["a", "b\ufeff"]);
  assert.deepEqual(words(" \t\r\n"), []);
});

test("strip trims like str.strip()", () => {
  assert.equal(strip("\u001f\u0085 a  b \u3000"), "a  b");
  assert.equal(strip("\ufeffa\ufeff"), "\ufeffa\ufeff");
  assert.equal(strip(" \n "), "");
});

test("length counts code points", () => {
  assert.equal(length("🚀"), 1);
  assert.equal(length("\ud800a"), 2);
});

test("repr follows Python's quoting and escaping", () => {
  assert.equal(repr("it's"), `"it's"`);
  assert.equal(repr("a'\"b"), `'a\\'"b'`);
  assert.equal(repr('say "x"'), `'say "x"'`);
  assert.equal(repr("é\u200b\u0007\\"), "'é\\u200b\\x07\\\\'");
  assert.equal(repr("\t\n\r \u00a0\u007f"), "'\\t\\n\\r \\xa0\\x7f'");
  assert.equal(repr("🚀\u{e0001}\ud800"), "'🚀\\U000e0001\\ud800'");
});
