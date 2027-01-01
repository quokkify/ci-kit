// Python str.isspace adds four information separators to Unicode White_Space.
export function strip(value: string) {
  return value.replace(/^[\p{White_Space}\x1c-\x1f]+|[\p{White_Space}\x1c-\x1f]+$/gu, "");
}

// PEP 383 surrogateescape. Preserve valid sequences, including a literal U+FFFD.
// Node's UTF-8 decoder would otherwise collapse distinct directory entries.
export function decodeName(raw: Buffer): string {
  const text = raw.toString("utf8");
  if (!text.includes("\ufffd")) return text;
  let result = "";
  for (let i = 0; i < raw.length;) {
    const byte = raw[i];
    const size = byte < 128 ? 1 : byte < 224 ? 2 : byte < 240 ? 3 : 4;
    const chunk = raw.subarray(i, i + size);
    const decoded = chunk.toString("utf8");
    if (Buffer.from(decoded).equals(chunk)) {
      result += decoded;
      i += size;
    } else {
      result += String.fromCharCode(0xdc00 + byte);
      i++;
    }
  }
  return result;
}

export function filename(name: string): string | Buffer {
  if (!/[\udc80-\udcff]/u.test(name)) return name;
  return Buffer.concat([...name].map(c => {
    const code = c.codePointAt(0)!;
    return code >= 0xdc80 && code <= 0xdcff ? Buffer.from([code - 0xdc00]) : Buffer.from(c);
  }));
}

export function compareNames(a: string, b: string): number {
  // Python orders Unicode scalars, including surrogateescaped bytes.
  for (let i = 0; i < Math.min(a.length, b.length);) {
    const left = a.codePointAt(i)!;
    const right = b.codePointAt(i)!;
    if (left !== right) return left - right;
    i += left > 0xffff ? 2 : 1;
  }
  return a.length - b.length;
}
