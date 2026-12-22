const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });

export const money = (amount: number) => dollars.format(amount);

/** "2026-12-23" -> "Wednesday 23 Dec". Parsed as a local date, not UTC midnight. */
export const day = (isoDate: string) =>
  new Date(`${isoDate}T00:00`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "short" });

/** The backend stores UTC times; SQLite drops the time zone, so add it back when missing. */
export const time = (isoDateTime: string) => {
  const hasZone = /(Z|[+-]\d\d:\d\d)$/.test(isoDateTime);
  return new Date(hasZone ? isoDateTime : `${isoDateTime}Z`).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
};
