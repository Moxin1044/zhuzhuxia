export type JsonPathToken = string | number | null;

export function jsonPathTokens(path: string): JsonPathToken[] {
  const expression = path.startsWith('$') ? path.slice(1) : path;
  const pattern = /\[("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|-?\d+|\*)\]|([^.[\]]+)/g;
  return [...expression.matchAll(pattern)].map((match) => {
    const bracket = match[1];
    if (bracket?.startsWith('"')) return JSON.parse(bracket) as string;
    if (bracket?.startsWith("'")) return bracket.slice(1, -1).replace(/\\(['\\])/g, '$1');
    if (bracket) return bracket === '*' ? null : Number(bracket);
    return match[2] === '*' ? null : match[2]!;
  });
}

export function jsonPath(tokens: JsonPathToken[], root = '$'): string {
  return tokens.reduce<string>((path, token) => {
    if (token === null) return `${path}[*]`;
    if (typeof token === 'number') return `${path}[${token}]`;
    if (/^[\p{L}_][\p{L}\p{N}_-]*$/u.test(token)) return `${path}${path ? '.' : ''}${token}`;
    return `${path}[${JSON.stringify(token)}]`;
  }, root);
}

export function appendJsonPath(path: string, key: string | number) {
  return jsonPath([key], path);
}

export function pathContains(parent: string, child: string): boolean {
  const a = jsonPathTokens(parent);
  const b = jsonPathTokens(child);
  return a.length <= b.length && a.every((token, index) => token === b[index]);
}
