import { aliases, codecs, tables } from "./xml-data.js";

// Python's Action lets codec exceptions escape its XML error handler (exit 1).
export class CodecError extends Error {}

function lookup(name: string) {
  return Object.hasOwn(aliases, name) ? aliases[name] : undefined;
}

export function codecTable(declared: string) {
  const key = declared.replace(/[-_]+/g, "_").replace(/_$/, "");
  const name = lookup(key) ?? lookup(key.replaceAll(".", "_")) ?? key;
  const entry = Object.hasOwn(codecs, name) ? codecs[name] : "LookupError";
  if (entry === "invalid") throw new Error("invalid XML: unknown encoding");
  if (typeof entry === "string") throw new CodecError(entry + ": cannot decode XML encoding");
  return tables[entry];
}

export function decodeBytes(body: string, table: string) {
  // Python's replacement character marks an undefined byte. Most tables
  // preserve the ASCII half, but hz, for example, rejects a literal tilde.
  const offset = 256 - table.length;
  if (offset && !/[\x80-\xff]/.test(body)) return body;
  // Bound scratch space even for a large report containing only high bytes.
  const buffer = new Uint16Array(8192);
  const chunks: string[] = [];
  for (let start = 0; start < body.length; start += buffer.length) {
    const size = Math.min(buffer.length, body.length - start);
    for (let i = 0; i < size; i++) {
      const byte = body.charCodeAt(start + i);
      const cp = byte < offset ? byte : table.charCodeAt(byte - offset);
      if (cp === 0xfffd) throw new Error("invalid XML: invalid byte sequence");
      buffer[i] = cp;
    }
    chunks.push(String.fromCharCode(...buffer.subarray(0, size)));
  }
  return chunks.join("");
}
