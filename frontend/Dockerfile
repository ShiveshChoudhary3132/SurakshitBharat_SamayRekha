FROM node:20-slim
WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ENV SR_BACKEND_URL=http://api:8000
RUN npm run build
EXPOSE 3000
CMD ["npm", "start"]
