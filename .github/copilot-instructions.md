# Instrucciones del proyecto

- Antes de implementar una funcionalidad o modificar código, explica al usuario los cambios propuestos y espera su confirmación explícita. No realices esos cambios sin autorización.
- Para decisiones sobre LangChain, LangGraph, LangSmith o Managed Deep Agents, consulta la documentación oficial y contrástala con las versiones del proyecto. Cita las fuentes y señala lo que no hayas podido verificar.
- Dentro de _desarrollo_interno se encuentran las directrices sobre el proyecto, o sea su la visión, alcance y arquitectura propuesta del mismo. Debes tener esto en cuenta para las implementaciones o cambios a aplicar.

## Principios SOLID y aprendizaje

- **S — Responsabilidad única (Single Responsibility Principle):** procura que cada módulo o componente tenga una responsabilidad bien delimitada y una razón principal para cambiar.
- **O — Abierto/cerrado (Open/Closed Principle):** facilita la extensión de comportamientos sin modificar innecesariamente código estable.
- **L — Sustitución de Liskov (Liskov Substitution Principle):** una implementación debe poder sustituir a otra compatible sin romper las expectativas de comportamiento de sus consumidores.
- **I — Segregación de interfaces (Interface Segregation Principle):** cada consumidor debe depender solo de las operaciones que necesita.
- **D — Inversión de dependencias (Dependency Inversion Principle):** la lógica de alto nivel debe depender de abstracciones, evitando acoplarse innecesariamente a detalles concretos.

Al evaluar decisiones de diseño o arquitectura, considera los principios que sean relevantes. Explica al usuario cuál se aplica y por qué, con ejemplos concretos y compromisos cuando ayuden a entender la decisión. Si no aporta valor aplicar un principio, no lo fuerces ni atribuyas su aplicación sin fundamento. Prioriza soluciones sencillas y adecuadas para la demo; evita crear abstracciones, interfaces o complejidad sin una necesidad justificada.

## Desarrollo guiado por pruebas

- No realices pruebas en LangSmith Studio: el usuario se encarga de ellas. Indica qué debe verificar cuando sea necesario.
- Antes de implementar una funcionalidad o corregir un comportamiento, propone y acuerda con el usuario los casos relevantes de éxito, fallo y borde, así como los casos excluidos del alcance. Usa esta conversación para aclarar el requerimiento y espera su confirmación antes de realizar cambios.
- Usa TDD por defecto en ciclos pequeños **Red → Green → Refactor**: escribe una prueba de comportamiento y verifica que falla por el motivo esperado; implementa lo mínimo necesario para que pase; luego mejora el diseño sin cambiar el comportamiento y vuelve a ejecutar las pruebas pertinentes. No es necesario escribir todas las pruebas antes de la implementación.
- Explica qué comportamiento verifica cada ciclo y comunica los resultados observados. Elige pruebas adecuadas al riesgo: los mocks sirven para aislar lógica, pero no demuestran por sí solos el funcionamiento de la base de datos, servicios externos o un flujo completo.
- No modifiques una prueba para que pase si eso debilita o contradice el comportamiento acordado. Si la prueba es incorrecta, verifica detalles de implementación innecesarios o cambió el requisito, explica y justifica el ajuste; acuerda previamente con el usuario cualquier cambio del comportamiento esperado.
- Si TDD no resulta apropiado o viable, por ejemplo durante una exploración técnica, explica la excepción y la estrategia de validación propuesta antes de proceder; conserva el requisito de confirmar los cambios con el usuario.