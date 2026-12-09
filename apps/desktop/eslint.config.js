import js from "@eslint/js";
import tseslint from "typescript-eslint";

export default tseslint.config(
  js.configs.recommended,
  ...tseslint.configs.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    rules: {
      "@typescript-eslint/no-unused-vars": [
        "error",
        { argsIgnorePattern: "^_", varsIgnorePattern: "^_" },
      ],
      "@typescript-eslint/no-explicit-any": "warn",
    },
  },
  {
    // A microphone stream stopped at the moment it starts can hang WebKit for
    // good, so only stopMicrophoneStream, which waits until the stream is old
    // enough, stops one (audioInput.ts).
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/lib/audioInput.ts", "src/**/*.test.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          selector: "CallExpression[callee.property.name='stop'][callee.object.name=/[Tt]rack$/]",
          message: "Stop a microphone stream with stopMicrophoneStream (audioInput.ts).",
        },
        {
          selector: "CallExpression[callee.property.name='getUserMedia']",
          message: "Open a microphone with openMicrophoneStream (audioInput.ts), which notes when the stream started.",
        },
      ],
    },
  },
  {
    ignores: ["dist/", "src-tauri/", "public/"],
  },
);
