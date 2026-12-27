// Everything about the site that is likely to change, in one place.
export const site = {
  // Placeholder until the site has its own domain. Also change `host` in
  // gitops apps/portraet/values.yaml.
  url: 'https://portraet.gormsboel.dk',
  name: '[Navn]',
  tagline: 'Portrætter i kul, blyant, akvarel og akryl',
  description: 'Portrætter i kul, blyant, akvarel og akryl. Se udstillingen, eller bestil et portræt.',
  // Shown on the contact page and used for enquiries. Empty = not ready yet.
  // This repository is public, so use an address made for the site.
  email: '',
  // false: search engines are kept out. true also refuses to build while there
  // are placeholder works.
  launched: false,
  // The first step towards the shop: shows prices on works that are for sale.
  showPrices: false,
};
