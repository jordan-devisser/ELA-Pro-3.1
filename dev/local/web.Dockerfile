FROM node:22-alpine

WORKDIR /workspace/apps/web

COPY apps/web/package.json apps/web/package-lock.json ./
RUN npm ci

COPY apps/web/ ./

EXPOSE 5173

CMD ["npm", "exec", "vite", "--", "--config", "vite.local.config.ts"]