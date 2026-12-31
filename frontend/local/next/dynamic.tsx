/** `next/dynamic` for a console with no Next.js server behind it. */
import { lazy, Suspense, type ComponentType } from "react";

type Loaded<Props> = ComponentType<Props> | { default: ComponentType<Props> };

interface DynamicOptions {
  ssr?: boolean;
  loading?: ComponentType<{ isLoading: boolean; pastDelay: boolean; error: null }>;
}

export default function dynamic<Props extends object>(
  load: () => Promise<Loaded<Props>>,
  { loading: Loading }: DynamicOptions = {},
): ComponentType<Props> {
  const Lazy = lazy(async () => {
    const loaded = await load();
    return "default" in loaded ? loaded : { default: loaded };
  }) as unknown as ComponentType<Props>;
  return function Dynamic(props: Props) {
    return (
      <Suspense fallback={Loading ? <Loading isLoading pastDelay error={null} /> : null}>
        <Lazy {...props} />
      </Suspense>
    );
  };
}
