import { defineConfig } from "vite";
export default defineConfig({
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("/three/build/three.core")) return "geometry";
          if (id.includes("/three/build/three.module")) return "renderer";
          if (id.includes("/three/examples/")) return "model-loaders";
        },
      },
    },
  },
});
