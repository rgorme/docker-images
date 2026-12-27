# portraet

A portrait artist's site: an exhibition that is to become a shop. Astro builds plain HTML
and pictures in several sizes, and nginx serves them. There is no JavaScript,
no cookies, no database and no secrets. The interface is in Danish. It is
deployed from rgorme/gitops (`apps/portraet`).

The look is deliberately neutral: a layout has not been chosen yet.

**This repository is public.** Commit pictures only in web size (about 1600
pixels on the long side), never the originals, and no private details. The
site itself never publishes more than 1600 pixels in width, and the build
removes camera data such as the location.

## Where things are

| To change | Go to |
|---|---|
| Name, address, e-mail, launched or not, show prices | `src/site.ts` |
| Colours, fonts, spacing | `src/styles/theme.css` |
| The frame around every page, the menu | `src/layouts/Page.astro` |
| How works are laid out | `src/components/WorkGrid.astro`, `src/pages/vaerker/[id].astro` |
| The works | `src/content/vaerker/` |
| Texts marked `[Pladsholder: …]` | `src/pages/om.astro`, `src/pages/bestilling.astro` |

## Add a work

A picture and a text file with the same name in `src/content/vaerker/`. The file
name becomes the address, so do not change it later.

```md
---
title: Navn på værket
medium: kul            # kul, blyant, akvarel, akryl
year: 2026
size: { width: 30, height: 40 }   # cm
image: ./navn-paa-vaerket.jpg
alt: Hvad billedet viser
featured: true         # on the front page
order: 10              # lowest first
status: exhibited      # exhibited, for-sale, sold
---

A few lines about the work, if any.
```

`src/content.config.ts` describes every field and checks them. The build fails
when a work is for sale without a `price`, or shows a well-known person
(`publicFigure: true`) and is for sale without `rightsCleared: true`.

## Run it

```sh
npm ci
npm run dev      # http://localhost:4321
npm run build    # checks types and content first
```

A new image needs a new `VERSION`.

Try changes on phone and tablet sizes too, upright and sideways: most visitors
will be on one.

## Launch

1. Real name, works, texts and e-mail address. Delete the `pladsholder-*` files.
2. The site's own domain in `src/site.ts`, and in gitops.
3. `launched: true`, which lets search engines in. The build refuses while there
   are placeholder works.

## Towards the shop

1. **Prices and enquiries**: `status: for-sale` with a `price`, and
   `showPrices: true`. The sale is agreed by e-mail. Nothing else is needed.
2. **Payment on the site**: needs a server. Add Astro's Node adapter, and make
   only the order pages run on it; the exhibition stays plain files. The payment
   key and database password come from Bitwarden and the database from pg-homelab,
   the way `apps/modus-fratribus` in gitops does it. The payment provider's
   address must be added to the Content-Security-Policy in `nginx.conf`.

Each original can only be sold once, so an order must reserve the work in the
database before payment starts. `status` here is only what the page shows.
