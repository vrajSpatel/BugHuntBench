# Runs the JavaScript target's tests (node:test, no npm install needed).
FROM node:22-slim
ENV TZ=UTC \
    NODE_NO_WARNINGS=1
WORKDIR /work
