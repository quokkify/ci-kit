import { starts, continues } from "./xml-data.js";

// Boundaries alternate between the first included and first excluded point.
export function expatNameChar(cp: number, first: boolean): boolean {
  const edges = first ? starts : continues;
  let low = 0, high = edges.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (edges[mid] <= cp) low = mid + 1;
    else high = mid;
  }
  return (low & 1) === 1;
}

export function checkName(name: string) {
  // Saxes checks ASCII at the start of the token, but can accept "a:1x".
  // Expat also requires a name start after the namespace separator.
  let first = true;
  for (const char of name) {
    const cp = char.codePointAt(0)!;
    if (cp < 128 ? first && !/[a-zA-Z_]/.test(char) : !expatNameChar(cp, first)) {
      throw new Error("invalid XML: invalid name");
    }
    first = char === ":";
  }
}
