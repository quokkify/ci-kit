export { SaxesParser } from "saxes";
import { starts, continues, extras } from "./xml-data.js";

export type NameEncoding = "utf-8" | keyof typeof extras;

// Boundaries alternate between the first included and first excluded point.
export function expatNameChar(cp: number, first: boolean, encoding: NameEncoding): boolean {
  if (encoding !== "utf-8" && extras[encoding][first ? 0 : 1].includes(cp)) return true;
  const edges = first ? starts : continues;
  let low = 0, high = edges.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (edges[mid] <= cp) low = mid + 1;
    else high = mid;
  }
  return (low & 1) === 1;
}

export function checkName(name: string, encoding: NameEncoding) {
  // Saxes checks ASCII at the start of the token, but can accept "a:1x".
  // Expat also requires a name start after the namespace separator.
  let first = true;
  for (const char of name) {
    const cp = char.codePointAt(0)!;
    if (cp < 128 ? first && !/[a-zA-Z_]/.test(char) : !expatNameChar(cp, first, encoding)) {
      throw new Error("invalid XML: invalid name");
    }
    first = char === ":";
  }
}
