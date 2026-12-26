export function plural(count: number, one: string, many = one + "s") {
  return `${count.toLocaleString("en-IN")} ${count === 1 ? one : many}`;
}

/** "3 days", for how long something took or how late it is. Rounded down, in hours up to two days. */
export function duration(seconds: number) {
  if (seconds < 60) return "under a minute";
  const [size, name]: [number, string] =
    seconds >= 2 * 86400
      ? [86400, "day"]
      : seconds >= 3600
        ? [3600, "hour"]
        : [60, "minute"];
  return plural(Math.floor(seconds / size), name);
}
