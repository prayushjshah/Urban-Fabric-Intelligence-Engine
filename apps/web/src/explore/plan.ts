/** SVG path data for a list of lines or rings (y flipped: north up). */
export function pathData(parts: [number, number][][], height: number, close: boolean): string {
  return parts
    .filter((p) => p.length > 1)
    .map((p) => 'M' + p.map(([x, y]) => `${x} ${height - y}`).join('L') + (close ? 'Z' : ''))
    .join('');
}
