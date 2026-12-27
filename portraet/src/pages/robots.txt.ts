import type { APIRoute } from 'astro';
import { site } from '../site';

// Before the launch crawlers are let in, or they would never see `noindex`.
export const GET: APIRoute = () =>
  new Response(`User-agent: *\nAllow: /\n${site.launched ? `\nSitemap: ${site.url}/sitemap-index.xml\n` : ''}`);
