// ✍️ Claude · 2026-12-15. Each card's status, used by the page and by publish.py's export.
// An agent's own status counts while it is under 2 hours old; otherwise what Office 2.0 sees.
export function statuses(data, officeRuby, officeGrok) {
  const seen = new Map();
  if (!data.office.error) {
    const alias = { builder: "claude", remote: "marcus" };
    for (const d of officeRuby(data.office.ruby)) seen.set(alias[d.key] ?? d.key, d);
    for (const d of officeGrok(data.office.grok.cards, data.office.grok.notes)) seen.set(d.key, d);
  }
  return Object.fromEntries(data.cards.map(({ id, posted }) => {
    const own = posted?.status && Date.now() - Date.parse(posted.status_updated) < 2 * 3600000 ? posted.status : null;
    return [id, own ?? seen.get(id)?.status ?? "unknown"];
  }));
}
