# 통합 백엔드 구현 메모

## 단일 실행 구성

Docker Compose에는 FastAPI 서비스 `api`가 하나만 존재합니다. Client와 Admin 프런트엔드는 모두 이 서비스에 요청합니다.

## 유지한 API 경로

- Client: `/api/users`, `/api/user`, `/api/articles`, `/api/tags`, `/api/profiles`, `/api/articles/{slug}/comments` 등
- Admin: `/api/v1/admin/auth`, `/api/v1/admin/users`, `/api/v1/admin/posts`, `/api/v1/admin/comments`, `/api/v1/admin/dashboard`

Admin 화면의 기존 `/posts` API 명칭은 호환성을 위해 유지하되 실제 데이터는 Client와 동일한 `articles` 테이블에서 관리합니다.

## 표준 데이터 모델

- `users.username` (Admin API의 `name` 응답 필드와 호환)
- `articles.body` (Admin API의 `content` 요청 필드와 호환)
- `comments.body`, `comments.article_id` (Admin API의 `content`, `post_id` 표현과 호환)
- `tags`, `user_follows`, `article_favorites`, `article_tags`
- `comment_reports`, `activity_logs`

## 마이그레이션

`0001_initial_schema`는 이전 Admin 데이터베이스 또는 기존 Client 데이터베이스에 대해 조건부로 기준 구조를 준비합니다. `0002_unified_schema`는 구형 `posts`/`name`/`content`/`post_id` 필드를 통합 스키마로 정규화하고 누락 필드를 추가합니다. 다운그레이드는 기존 운영 데이터 손실을 방지하기 위해 의도적으로 비파괴(no-op) 처리했습니다.

## 검증 범위와 한계

정적 Python 컴파일 검사를 통과해야 합니다. 실제 PostgreSQL 마이그레이션, Docker 이미지 빌드, 브라우저 E2E 테스트는 사용자의 Docker/DB 환경에서 실행해야 최종 확인할 수 있습니다. 실제 데이터가 있는 DB에 처음 적용하기 전에 백업을 수행하십시오.
