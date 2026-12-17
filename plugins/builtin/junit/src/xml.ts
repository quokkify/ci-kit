import { checkName, type NameEncoding, SaxesParser } from "./xml-names.js";
import { CodecError, codecTable, decodeBytes } from "./xml-encoding.js";
import { strip } from "./text.js";
import { Decimal } from "decimal.js";
import type { SaxesTagNS } from "saxes";

// Python Decimal adds in the default context, including at suite boundaries.
const Seconds = Decimal.clone({ precision: 28, rounding: Decimal.ROUND_HALF_EVEN });

export class Stats {
  tests = 0n;
  errors = 0n;
  failures = 0n;
  skipped = 0n;
  duration = new Seconds(0);

  add(other: Stats) {
    this.tests += other.tests;
    this.errors += other.errors;
    this.failures += other.failures;
    this.skipped += other.skipped;
    this.duration = this.duration.plus(other.duration);
  }

  get passed() { return this.tests - this.errors - this.failures - this.skipped; }
}

function count(raw: string | undefined, name: string) {
  if (!raw) return 0n;
  if (!/^[0-9]{1,12}$/.test(raw)) throw new Error(name + " must be a non-negative integer");
  return BigInt(raw);
}

// Decimal accepts Unicode decimal digits. Each contiguous range consists
// of one or more complete runs of 0..9.
function decimalDigit(digit: string) {
  const code = digit.codePointAt(0)!;
  let start = code;
  while (/\p{Nd}/u.test(String.fromCodePoint(start - 1))) start--;
  return String((code - start) % 10);
}

function duration(raw: string | undefined, name: string) {
  if (!raw) return new Seconds(0);
  if ([...raw].length > 64) throw new Error(name + " is too long");
  const normalized = /[^\x00-\x7f]/.test(raw) ? raw.replace(/\p{Nd}/gu, decimalDigit) : raw;
  const text = strip(normalized).replaceAll("_", "");
  const bound = name + " must be finite, non-negative, and at most 315576000";
  if (/^[+-]?(?:s?nan\d*|inf(?:inity)?)$/i.test(text)) throw new Error(bound);
  const match = /^[+-]?(\d*)(?:\.(\d*))?(?:e([+-]?\d+))?$/i.exec(text);
  if (!match || !(match[1] || match[2])) throw new Error(name + " must be a finite non-negative number");
  const exponent = BigInt(match[3] ?? 0) - BigInt(match[2]?.length ?? 0);
  const digits = (match[1] + (match[2] ?? "")).replace(/^0+/, "");
  // Match the construction limits of CPython Decimal before the JUnit bounds.
  if (exponent + BigInt(Math.max(0, digits.length - 1)) > 999999999999999999n ||
      exponent < -1999999999999999997n) {
    throw new Error(name + " must be a finite non-negative number");
  }
  if (digits && (text.startsWith("-") || exponent > 9n)) throw new Error(bound);
  const value = new Seconds(text);
  if (value.gt(315576000)) throw new Error(bound);
  if (exponent < -18n || exponent > 9n) throw new Error(name + " must use no more than 18 fractional digits");
  return value;
}

type Case = { time?: string, error: boolean, failure: boolean, skipped: boolean };
type Suite = { totals?: Record<string, string>, children: Suite[], cases: Case[] };

function aggregate(suite: Suite, depth = 0): Stats {
  if (depth > 128) throw new Error("testsuite nesting exceeds 128");
  const result = new Stats();
  const a = suite.totals;
  if (a) {
    result.skipped = count(a.skipped, "skipped") + count(a.disabled, "disabled");
    result.tests = count(a.tests, "tests");
    result.failures = count(a.failures, "failures");
    result.errors = count(a.errors, "errors");
    result.duration = duration(a.time, "time");
    if (result.passed < 0n) throw new Error("failures + errors + skipped exceeds tests");
  } else if (suite.children.length) {
    for (const child of suite.children) result.add(aggregate(child, depth + 1));
  } else if (suite.cases.length) {
    for (const item of suite.cases) {
      result.tests++;
      if (item.error) result.errors++;
      else if (item.failure) result.failures++;
      else if (item.skipped) result.skipped++;
      result.duration = result.duration.plus(duration(item.time, "testcase time"));
    }
  } else throw new Error("no testcase elements or testsuite summary attributes found");
  return result;
}

function declaration(text: string): string | undefined {
  if (!/^\uFEFF?<\?xml\s/.test(text)) return undefined;
  const end = text.indexOf("?>");
  if (end < 0) throw new Error("invalid XML: incomplete declaration");
  // An ill-formed declaration fails before Expat attempts a codec lookup.
  const header = text.slice(0, end);
  const match = /^\uFEFF?<\?xml[ \t\r\n]+version[ \t\r\n]*=[ \t\r\n]*(["'])[\w.-]*\1[ \t\r\n]+encoding[ \t\r\n]*=[ \t\r\n]*(["'])([a-zA-Z][a-zA-Z0-9._-]*)\2(?:[ \t\r\n]+standalone[ \t\r\n]*=[ \t\r\n]*(["'])(?:yes|no)\4)?[ \t\r\n]*$/.exec(header);
  if (!match && /\sencoding\s*=/.test(header)) throw new Error("invalid XML: invalid declaration");
  return match?.[3].toLowerCase();
}

function decode(raw: Buffer): [string, NameEncoding] {
  // The reference scans bytes, so ASCII markers inside UTF-16 comments and
  // CDATA are harmless. Actual UTF-16 DTDs are rejected by the parser below.
  const bytes = raw.toString("latin1");
  if (/<!DOCTYPE|<!ENTITY/i.test(bytes)) throw new Error("DTD and entity declarations are not accepted");
  const prefix = raw.length >= 2 ? raw.readUInt16BE(0) : 0;
  const wide = prefix === 0xfffe || raw[1] === 0 ? "utf-16le"
    : prefix === 0xfeff || raw[0] === 0 ? "utf-16be" : undefined;
  const mismatch = "invalid XML: encoding specified in XML declaration is incorrect";
  function strict(encoding: string) {
    try {
      return new TextDecoder(encoding, { fatal: true, ignoreBOM: true }).decode(raw);
    } catch {
      throw new Error("invalid XML: invalid byte sequence");
    }
  }
  if (wide) {
    const xml = strict(wide);
    const declared = declaration(xml);
    if (declared && declared !== "utf-16" && declared !== wide) {
      // Expat consults the unknown-encoding handler before reading the body.
      if (!["utf-8", "utf-16le", "utf-16be", "iso-8859-1", "us-ascii"].includes(declared)) codecTable(declared);
      throw new Error(mismatch);
    }
    return [xml, wide];
  }
  const bom = raw[0] === 0xef && raw[1] === 0xbb && raw[2] === 0xbf;
  const body = bom ? bytes.slice(3) : bytes;
  const declared = declaration(body) ?? "utf-8";
  switch (declared) {
    case "utf-8": return [strict("utf-8"), "utf-8"];
    case "iso-8859-1":
      // WHATWG TextDecoder aliases Latin-1 to Windows-1252.
      return [body, "iso-8859-1"];
    case "us-ascii":
      if (/[^\x00-\x7f]/.test(body)) throw new Error("invalid XML: invalid byte sequence");
      return [body, "utf-8"];
    case "utf-16":
    case "utf-16le":
    case "utf-16be":
      throw new Error(mismatch);
    default: return [decodeBytes(body, codecTable(declared)), "utf-8"];
  }
}

// Keep only the suite hierarchy and fallback testcase fields. Never retain
// output text, stack traces or arbitrary XML nodes. Validate even ignored XML.
function parse(xml: string, encoding: NameEncoding): Stats {
  const parser = new SaxesParser({ xmlns: true, defaultXMLVersion: "1.0", forceXMLVersion: true });
  const stack: { suite?: Suite, item?: Case }[] = [];
  let root: Suite | undefined;
  let rootName = "";
  let current: Suite | undefined;
  parser.on("doctype", () => { throw new Error("DTD and entity declarations are not accepted"); });
  parser.on("error", () => {
    throw new Error("invalid XML: malformed document at line " + parser.line + ", column " + parser.column);
  });
  parser.on("processinginstruction", ({ target }) => checkName(target, encoding));
  parser.on("attribute", attr => checkName(attr.name, encoding));
  parser.on("opentag", (tag: SaxesTagNS) => {
    checkName(tag.name, encoding);
    const parent = stack.at(-1);
    const attrs = tag.attributes;
    const frame: typeof stack[number] = {};
    if (!parent || (parent.suite && tag.local === "testsuite")) {
      const suite: Suite = { children: [], cases: [] };
      if (attrs.tests) {
        suite.totals = Object.create(null);
        for (const key of ["tests", "failures", "errors", "skipped", "disabled", "time"]) {
          if (attrs[key]) suite.totals![key] = attrs[key].value;
        }
      }
      if (!parent) {
        root = suite;
        rootName = tag.local;
      } else {
        parent.suite!.children.push(suite);
        parent.suite!.cases.length = 0;
      }
      frame.suite = current = suite;
    } else if (current && !current.totals && !current.children.length && tag.local === "testcase") {
      frame.item = {
        time: attrs.time?.value, error: false, failure: false,
        skipped: ["disabled", "notrun", "skipped"].includes(attrs.status?.value.toLowerCase() ?? ""),
      };
      current.cases.push(frame.item);
    }
    if (parent?.item && (tag.local === "error" || tag.local === "failure" || tag.local === "skipped")) {
      parent.item[tag.local] = true;
    }
    stack.push(frame);
  });
  parser.on("closetag", () => {
    if (stack.pop()?.suite) current = stack.at(-1)?.suite;
  });
  // Expat accepts an empty version or any sequence of ASCII letters,
  // digits, dots, underscores and hyphens. Saxes requires 1.x even in
  // forced XML 1.0 mode. Rewrite only a complete, valid version token.
  const version = /^(\uFEFF?<\?xml[ \t\r\n]+version[ \t\r\n]*=[ \t\r\n]*)(["'])[\w.-]*\2/;
  parser.write(xml.replace(version, '$1"1.0"')).close();
  if (!root || !["testsuite", "testsuites"].includes(rootName)) {
    throw new Error("root element must be testsuite or testsuites");
  }
  return aggregate(root);
}

export function parseJUnit(raw: Buffer, source: string) {
  try {
    return parse(...decode(raw));
  } catch (error) {
    if (error instanceof CodecError) throw error;
    throw new Error(source + ": " + (error instanceof Error ? error.message : "invalid XML"));
  }
}
