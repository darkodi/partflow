// Orders have long ids (UUIDs). Eight characters are enough to tell them apart on screen.
export const shortId = (id: string): string => id.slice(0, 8);
