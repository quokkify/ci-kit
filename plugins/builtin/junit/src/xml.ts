import { Decimal } from "decimal.js";
import { SaxesParser, type SaxesTagNS } from "saxes";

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
  const text = normalized.trim().replaceAll("_", "");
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

function decode(raw: Buffer) {
  const prefix = raw.length >= 2 ? raw.readUInt16BE(0) : 0;
  let encoding = "utf-8";
  if (prefix === 0xfffe || prefix === 0x3c00) encoding = "utf-16le";
  if (prefix === 0xfeff || prefix === 0x003c) encoding = "utf-16be";
  if (encoding === "utf-8") {
    const declaration = /^<\?xml\s+[^?]*encoding\s*=\s*["']([^"']+)["']/i.exec(raw.toString("latin1", 0, 512));
    if (declaration) encoding = declaration[1].toLowerCase();
  }
  try {
    return new TextDecoder(encoding, { fatal: true }).decode(raw);
  } catch {
    throw new Error("invalid XML: not well-formed (invalid token): line 1, column 0");
  }
}

function xmlError(xml: string, position: number, message: string) {
  let index = position;
  let reason = "not well-formed (invalid token)";
  if (message.includes("duplicate attribute")) {
    reason = "duplicate attribute";
    const tag = xml.lastIndexOf("<", position);
    const names = new Set<string>();
    for (const attr of xml.slice(tag, position).matchAll(/\s+([^\s=]+)\s*=\s*(?:"[^"]*"|'[^']*')/g)) {
      if (names.has(attr[1])) {
        index = tag + attr.index! + attr[0].indexOf(attr[1]);
        break;
      }
      names.add(attr[1]);
    }
  } else if (message.includes("unbound namespace prefix")) {
    reason = "unbound prefix";
    index = xml.lastIndexOf("<", position);
  } else if (message.includes("only one root")) {
    reason = "junk after document element";
    index = xml.lastIndexOf("<", position);
  } else if (message.includes("text data outside of root") && xml.lastIndexOf(">", position) >= 0) {
    reason = "junk after document element";
    const end = xml.lastIndexOf(">", position) + 1;
    index = end + xml.slice(end).search(/\S/);
  } else if (message.includes("unexpected close tag")) {
    reason = "mismatched tag";
    index = xml.lastIndexOf("</", position) + 2;
  } else if (message.includes("undefined entity")) {
    reason = "undefined entity";
    index = xml.lastIndexOf("&", position);
  } else if (message.includes("unclosed tag") || message.includes("document must contain")) {
    const start = xml.lastIndexOf("<");
    if (start > xml.lastIndexOf(">")) {
      reason = "unclosed token";
      index = start;
    } else reason = "no element found";
  } else if (message.includes("text data outside of root") && xml.indexOf(">") < 0) {
    reason = "syntax error";
    index = 0;
  } else index = Math.max(0, position - 1);
  const lines = xml.slice(0, index).split(/\r\n?|\n/);
  throw new Error("invalid XML: " + reason + ": line " + lines.length + ", column " + [...lines.at(-1)!].length);
}

// Keep only the suite hierarchy and fallback testcase fields. Never retain
// output text, stack traces or arbitrary XML nodes. Validate even ignored XML.
function parse(xml: string): Stats {
  if (/<!DOCTYPE|<!ENTITY/i.test(xml)) throw new Error("DTD and entity declarations are not accepted");
  const parser = new SaxesParser({ xmlns: true });
  const stack: { suite?: Suite, item?: Case }[] = [];
  let root: Suite | undefined;
  let rootName = "";
  let current: Suite | undefined;
  parser.on("doctype", () => { throw new Error("DTD and entity declarations are not accepted"); });
  parser.on("error", error => xmlError(xml, parser.position, error.message));
  parser.on("opentag", (tag: SaxesTagNS) => {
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
  parser.write(xml).close();
  if (!root || !["testsuite", "testsuites"].includes(rootName)) {
    throw new Error("root element must be testsuite or testsuites");
  }
  return aggregate(root);
}

export function parseJUnit(raw: Buffer, source: string) {
  try {
    return parse(decode(raw));
  } catch (error) {
    throw new Error(source + ": " + (error instanceof Error ? error.message : "invalid XML"));
  }
}
