# ELA Pro web frontend

This directory contains the ELA Pro single-page application. It is built with React, TypeScript and Vite, uses React Router for navigation, and authenticates users with Microsoft Entra External ID through MSAL.

For whole-system setup, start with the [repository README](../../README.md) and the [local development guide](../../dev/local/README.md). This document focuses on the frontend itself.

## Run and check the app

The recommended local workflow runs the web app, API, database and mock identities together from the repository root:

```powershell
.\dev.ps1 up
```

The local harness replaces the real MSAL packages with development-only adapters. Select an identity with `?as=student`, `?as=teacher`, or `?as=admin`; see the [local development guide](../../dev/local/README.md#open-the-react-frontend) for the URLs and seeded accounts.

To run only the Vite app against a real Entra/API environment:

```powershell
cd apps/web
npm ci
npm run dev
```

Create an ignored `.env.local` beside `package.json` when running standalone:

```dotenv
VITE_API_BASE_URL=http://localhost:8000
VITE_ENTRA_CLIENT_ID=<SPA application client ID>
VITE_ENTRA_AUTHORITY=<tenant authority URL>
VITE_ENTRA_REDIRECT_URI=http://localhost:5173/auth/callback
VITE_ENTRA_API_SCOPE=api://<API application client ID>/access_as_user
```

All `VITE_*` values are compiled into public browser code. Never put secrets in them. `VITE_API_BASE_URL` defaults to `http://localhost:8000`; the redirect URI defaults to the current origin. The other values should be set explicitly outside the mock local environment.

## Source structure

```text
apps/web/
|-- public/                    # Static assets and Azure Static Web Apps routing config
|-- src/
|   |-- assets/                # Images imported by React components
|   |-- auth/msalConfig.ts     # MSAL instance, cache policy and requested API scope
|   |-- components/            # Components and utilities shared across routes/features
|   |-- features/
|   |   |-- student/           # Student dashboard, exam flow and data hooks
|   |   |-- teacher/           # Teacher dashboard and review workflow
|   |   `-- admin/             # User, subscription, activity and metrics administration
|   |-- services/              # Provider-free toast store and fetch error observer
|   |-- App.tsx                # Routes, current-user lookup and role guards
|   |-- App.css                # Shared page, form, table and submission styles
|   |-- index.css              # Document-wide baseline styles
|   `-- main.tsx               # React root, MSAL provider and global toast setup
|-- index.html                 # Vite HTML entry point
|-- vite.config.ts             # Production/standalone Vite configuration
`-- package.json               # Frontend scripts and dependencies
```

`main.tsx` installs the HTTP error observer, wraps the application in `MsalProvider`, and mounts the single global `ToastViewport`. `App.tsx` owns the router and authentication gate. Feature directories own role-specific UI and state; reusable, cross-feature UI belongs in `components`.

### Routes

| Route | Access | Purpose |
| --- | --- | --- |
| `/` | Public | Microsoft login or redirect to the signed-in user's dashboard |
| `/auth/callback` | Public callback | Completes MSAL sign-in and loads the backend user |
| `/student` | Student | Submission history, progress, usage and review requests |
| `/student/exam` | Student | Timed exam, draft saving and submission |
| `/teacher` | Teacher | Student progress, submissions and review work |
| `/admin` | Administrator | Users, subscriptions, activity and platform metrics |
| `/account` | Any recognized role | Account details; students also see subscription management |

Development routes `/__preview/student`, `/__preview/student/exam`, `/__preview/teacher`, `/__preview/admin`, and `/__preview/account` are omitted from production builds and are not a replacement for authenticated end-to-end testing.

## Reusable components and utilities

| Module | Responsibility |
| --- | --- |
| `TopBanner` | Shared brand header, home navigation, account menu and MSAL logout |
| `WelcomeBanner` | Student/teacher greeting and summary presentation; callers supply the data |
| `SubmissionDetail` | Shared student/teacher rendering of prompts, responses, scores, criteria and annotations |
| `ScoreTrend` | Filterable student score trend visualization |
| `AccountDetails` | Shared account view and the student subscription entry point |
| `Subscription` | Student plan, usage and history UI; also exports subscription data hooks |
| `LoginPage` / `LoginLoadingScreen` | Public authentication and redirect-progress states |
| `ToastViewport` | Accessible global renderer for notifications; mount it only once in `main.tsx` |

## Styling and themes

- `index.css` defines the document baseline: Arial/Helvetica, slate text and a pale blue-grey page background.
- `App.css` contains styles shared by login/account pages, student dashboard sections, tables, dialogs, submission details and subscription UI.
- Reusable components and role features keep a neighbouring `.css` file.
- Role accents are blue for student/default UI, green for teacher UI, and purple for administrator UI. Error, warning and success states use red, amber and green consistently.
- Responsive rules live with the component or feature they affect. Preserve keyboard focus styles, semantic roles, reduced-motion behaviour and mobile layouts when extending existing patterns.

## Authentication and API calls

The authentication flow is:

1. `auth/msalConfig.ts` creates `PublicClientApplication` and stores MSAL state in `sessionStorage`.
2. `main.tsx` makes that instance available through `MsalProvider`.
3. The login page starts `loginRedirect(tokenRequest)`.
4. `App.tsx` obtains the API token with `acquireTokenSilent`; if user interaction is required, it falls back to `acquireTokenRedirect`.
5. The access token is sent as `Authorization: Bearer <token>` to `GET /api/v1/me`. The backend response is the source of truth for the user's active state and `student`, `teacher`, or `admin` role.
6. `ProtectedRoute` sends users to the appropriate role dashboard. Feature hooks and dashboards acquire a token in the same silent-then-redirect pattern before authenticated API requests.
7. `TopBanner` signs out with `logoutRedirect`.

New API calls should use `VITE_API_BASE_URL`, request the scope exported as `tokenRequest`, attach the bearer token, handle `InteractionRequiredAuthError`, and support cancellation with `AbortController` where a request is tied to a component lifecycle. See the [API guide](../../docs/api/README.md) for endpoint contracts.

## Toast messages

`services/toastService.ts` is a provider-free notification store and can be imported from any frontend module:

```tsx
import { toastService } from '../../services/toastService'

toastService.success('Exam submitted successfully.')
toastService.info('The existing submission was kept.', {
  title: 'Already submitted',
  dedupeKey: 'exam-already-submitted',
})
```

Use `success`, `info`, or `warning` for outcomes that are not already represented by an HTTP failure. `error` is also available for client-side failures. Options include `title`, `durationMs` (`0` keeps a toast open), and `dedupeKey`. The store displays at most five notifications, replaces matching dedupe keys, and pauses dismissal while a toast is hovered or focused.

`installHttpErrorToastObserver()` is installed once in `main.tsx` and observes `fetch` requests to the configured backend `/api/` paths. It automatically turns non-success responses and network failures into error toasts, while leaving the original `Response` available to the caller. Components may still show inline errors when the surrounding page needs persistent context, but should not emit a second generic toast for the same failed response.

Expected non-success responses that should stay quiet are listed in `QUIET_RESPONSES` in `services/httpErrorToastObserver.ts`. Aborted requests are ignored. Add narrowly defined exceptions there rather than suppressing all errors from an endpoint.

## Deployment notes

`public/staticwebapp.config.json` rewrites client-side routes to `index.html`, so direct navigation and refreshes work in Azure Static Web Apps. Changes under `apps/web` trigger the frontend deployment workflow, which builds `dist` with the configured GitHub `VITE_*` variables. See the [Azure deployment guide](../../docs/deployment/azure-deployment-guide.md) for environment and Entra registration details.
