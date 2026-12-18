import { useState } from "react";
import { RouterProvider } from "react-router";
import type { ThemeId } from "@/styles/themes";
import { AppProviders, createQueryClient } from "./providers";
import { createAppRouter } from "./router";

export function App({ theme }: { theme: ThemeId }) {
  const [client] = useState(createQueryClient);
  const [router] = useState(createAppRouter);
  return (
    <AppProviders client={client} theme={theme}>
      <RouterProvider router={router} />
    </AppProviders>
  );
}
