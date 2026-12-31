/** `next-intl/server`, so that `src/i18n.ts` can be asked for a locale's messages. */
export const getRequestConfig = <Config>(config: Config): Config => config;
