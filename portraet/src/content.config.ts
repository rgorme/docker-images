import { defineCollection } from 'astro:content';
import { glob } from 'astro/loaders';
import { z } from 'astro/zod';
import { media } from './lib/media';

const works = defineCollection({
  loader: glob({ base: './src/content/vaerker', pattern: '*.md' }),
  schema: ({ image }) =>
    z
      .object({
        title: z.string(),
        medium: z.enum(media),
        year: z.number().int().optional(),
        // Centimetres, without the frame.
        size: z.object({ width: z.number().positive(), height: z.number().positive() }).optional(),
        image: image(),
        // What the picture shows, for people who cannot see it.
        alt: z.string().min(1),
        // On the front page.
        featured: z.boolean().default(false),
        // Lowest first.
        order: z.number().default(100),
        // Not a real work. The site cannot launch with these.
        placeholder: z.boolean().default(false),

        // The shop.
        status: z.enum(['exhibited', 'for-sale', 'sold']).default('exhibited'),
        // Whole kroner, including VAT if any.
        price: z.number().int().positive().optional(),
        // Shows a well-known person. It can be exhibited, but is not put up for
        // sale before someone has checked that it may be: both the person's
        // rights and those of whoever took the photo it was made from.
        publicFigure: z.boolean().default(false),
        rightsCleared: z.boolean().default(false),
      })
      .refine((work) => work.status !== 'for-sale' || work.price !== undefined, {
        message: 'A work that is for sale needs a price',
        path: ['price'],
      })
      .refine((work) => work.status !== 'for-sale' || !work.publicFigure || work.rightsCleared, {
        message: 'A portrait of a public figure needs rightsCleared: true before it is for sale',
        path: ['rightsCleared'],
      }),
});

export const collections = { works };
