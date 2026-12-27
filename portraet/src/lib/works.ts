import { getCollection, type CollectionEntry } from 'astro:content';
import { site } from '../site';

export type Work = CollectionEntry<'works'>;

/** Every work, in the order they are shown. */
export async function getWorks(): Promise<Work[]> {
  const works = await getCollection('works');
  const placeholders = works.filter((work) => work.data.placeholder);
  if (site.launched && placeholders.length > 0) {
    throw new Error(`site.launched is true, but these works are placeholders: ${placeholders.map((work) => work.id).join(', ')}`);
  }
  return works.sort((a, b) => a.data.order - b.data.order || a.id.localeCompare(b.id));
}

export function formatPrice(kroner: number): string {
  return new Intl.NumberFormat('da-DK', { style: 'currency', currency: 'DKK', maximumFractionDigits: 0 }).format(kroner);
}

export function mailto(subject: string): string {
  return `mailto:${site.email}?subject=${encodeURIComponent(subject)}`;
}
