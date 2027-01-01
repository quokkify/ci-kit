/** Character class of Python's str.isspace, for patterns with the u flag. */
export const SPACE = "[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]";

const SPACES = new RegExp(`${SPACE}+`, "u");
const ONE_SPACE = new RegExp(SPACE, "u");
const UNPRINTABLE = /[\p{C}\p{Z}]/u;
const ESCAPES: ReadonlyMap<string, string> = new Map([["\t", "\\t"], ["\n", "\\n"], ["\r", "\\r"], ["\\", "\\\\"]]);

export function words(text: string): string[] {
  return text.split(SPACES).filter(Boolean);
}

export function strip(text: string): string {
  // Not a pattern anchored at the end: it takes quadratic time on a long run of spaces inside the text.
  let start = 0;
  let end = text.length;
  while (start < end && ONE_SPACE.test(text.charAt(start))) start++;
  while (end > start && ONE_SPACE.test(text.charAt(end - 1))) end--;
  return text.slice(start, end);
}

export function length(text: string): number {
  return [...text].length;
}

function escape(char: string): string {
  const code = char.codePointAt(0)!;
  const [prefix, width] = code < 0x100 ? ["x", 2] as const : code < 0x10000 ? ["u", 4] as const : ["U", 8] as const;
  return `\\${prefix}${code.toString(16).padStart(width, "0")}`;
}

export function repr(text: string): string {
  const quote = text.includes("'") && !text.includes('"') ? '"' : "'";
  const body = Array.from(text, char => {
    if (char === quote) return `\\${char}`;
    return ESCAPES.get(char) ?? (char !== " " && UNPRINTABLE.test(char) ? escape(char) : char);
  });
  return `${quote}${body.join("")}${quote}`;
}
