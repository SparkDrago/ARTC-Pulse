The deployed app ships a compressed headless Chromium bundle here for the GreytHR browser sign-in
(`chromium.br`, `al2023.tar.br`, `fonts.tar.br`, `swiftshader.tar.br`). They are about 70 MB and are
not stored in git. Copy them from the existing `deploy-source/app/browser/` folder (or the live
Vercel deployment) before building a deployment from this repository.
