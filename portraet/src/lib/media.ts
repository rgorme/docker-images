// The key is the frontmatter value and the address (/teknik/<key>).
export const mediaNames = {
  kul: 'Kul',
  blyant: 'Blyant',
  akvarel: 'Akvarel',
  akryl: 'Akryl',
} as const;

export type Medium = keyof typeof mediaNames;

export const media = Object.keys(mediaNames) as [Medium, ...Medium[]];
