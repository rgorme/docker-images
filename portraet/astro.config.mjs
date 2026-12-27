import sitemap from '@astrojs/sitemap';
import { defineConfig } from 'astro/config';
import { site } from './src/site.ts';

export default defineConfig({
  site: site.url,
  // Plain files: /vaerker is vaerker.html, which nginx.conf looks up.
  trailingSlash: 'never',
  build: {
    format: 'file',
    // The Content-Security-Policy in nginx.conf allows no inline styles.
    inlineStylesheets: 'never',
  },
  // The policy allows no inline scripts either, so Vite must not inline them.
  vite: { build: { assetsInlineLimit: 0 } },
  integrations: site.launched ? [sitemap()] : [],
});
