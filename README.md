# org-ci-workflows

Workflows reutilizables de CI para la organización TechECS.

## Conventional Commits (IA)

`.github/workflows/conventional-commits-enforcement.yml` reescribe el **mensaje**
del último commit de un push para que cumpla
[Conventional Commits](https://www.conventionalcommits.org/), usando Gemini.
Nunca modifica el contenido del commit.

### Uso desde otro repositorio

```yaml
# .github/workflows/commit-governance.yml
name: Commit Governance
on:
  push:
    branches: [main]

permissions:
  contents: write

jobs:
  governance:
    uses: TechECS/org-ci-workflows/.github/workflows/conventional-commits-enforcement.yml@main
    with:
      gemini-model: gemini-3.5-flash   # opcional
    secrets:
      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
```

### Notas

- Solo actúa en eventos `push` a ramas; omite commits que ya cumplen la norma y los merges.
- Publica con `git push --force-with-lease`: si la rama está protegida contra
  force-push, el bot debe estar autorizado a saltarse esa regla.
- Si `TechECS/org-ci-workflows` es privado, hay que permitir el acceso desde
  *Settings → Actions → General → Access* para que los repos de la organización
  puedan usar el workflow y descargar el script.
- Reintentos ante saturación de Gemini: esperas de 5 y 10 minutos (máx. 3 intentos).
