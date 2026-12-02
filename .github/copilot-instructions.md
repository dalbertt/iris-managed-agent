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