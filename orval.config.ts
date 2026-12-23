// frontend/openapi.yaml から、TanStack Query の queryOptions・Zod のスキーマ・MSW の handler を生成する
import { defineConfig } from "orval";

export default defineConfig({
  preview: {
    input: "./frontend/openapi.yaml",
    output: {
      target: "./frontend/src/shared/api/generated/preview.ts",
      schemas: "./frontend/src/shared/api/generated/model",
      client: "react-query",
      mock: true,
      clean: true,
      override: {
        // exactOptionalPropertyTypes を満たすよう、省略できる項目を undefined にせず項目ごと省く
        mock: { exactOptional: true },
        mutator: { path: "./frontend/src/shared/adapters/api-client.ts", name: "apiClient" },
        query: { useQuery: true, useSuspenseQuery: false },
      },
    },
  },
  previewZod: {
    input: "./frontend/openapi.yaml",
    output: {
      target: "./frontend/src/shared/api/generated/preview.zod.ts",
      client: "zod",
    },
  },
});
