# ---- build ----
FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# ---- serve ----
FROM nginx:1.27-alpine
COPY --chmod=755 retain-assets.sh /docker-entrypoint.d/40-retain-assets.sh
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
# تشغيل nginx كمستخدم غير مميز (docker:S6471): pid في /tmp والكاش مملوك لـ nginx،
# والمنفذ 8080 غير مميز. المنفذ الخارجي في compose يبقى 8080 كما هو.
RUN mkdir -p /var/cache/nginx/mozad && sed -i 's|pid .*nginx\.pid;|pid /tmp/nginx.pid;|' /etc/nginx/nginx.conf \
 && chown -R nginx:nginx /var/cache/nginx /usr/share/nginx/html \
 && chmod 755 /usr/share/nginx/html
USER nginx
EXPOSE 8080
