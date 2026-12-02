// Generated day cards are ledger assets, not catalog /cards/:slug pages.
export function verifyCard(entry, catalog = []) {
  const card = catalog.find(c => c.slug === entry?.card_slug);
  if (card) return {...card, href: '/cards/' + encodeURIComponent(card.slug)};
  if (!/^day-card:[0-9a-f-]{36}$/i.test(entry?.card_slug || '')) return null;
  const image = entry?.payload?.image_path;
  // Only allow the generated asset namespace; never render arbitrary payload URLs.
  if (typeof image !== 'string' || !/^\/assets\/daycards\/[a-zA-Z0-9_-]+\.(png|webp|jpg|jpeg)$/.test(image)) return null;
  return {image_url: image, name_en: entry.card_slug, href: null};
}
