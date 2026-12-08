"""De un mensaje protobuf a la forma de cable del contrato, y de vuelta.

La "forma de cable" es la del binding REST: Decimal, fechas y UUID como texto,
listas como listas. El `ResourceHandler` del framework ya valida esa forma, así
que el servidor gRPC no necesita una segunda validación propia.
"""


def tiene(mensaje, campo):
    """Si el campo vino en el mensaje. Los repetidos y los escalares sin
    presencia (proto3 sin `optional`) cuentan siempre como presentes."""
    descriptor = mensaje.DESCRIPTOR.fields_by_name[campo]
    if descriptor.is_repeated:
        return True
    if descriptor.has_presence:
        return mensaje.HasField(campo)
    return True


def a_cable(mensaje, specs, mascara=None):
    """`{campo: valor}` con los campos de `specs` presentes en el mensaje.

    Con `mascara`, solo los nombrados en ella; uno nombrado que no tiene valor
    es un null explícito.
    """
    salida = {}
    for spec in specs:
        if mascara is not None and spec.name not in mascara:
            continue
        if spec.name not in mensaje.DESCRIPTOR.fields_by_name:
            continue
        if spec.many:
            salida[spec.name] = list(getattr(mensaje, spec.name))
        elif tiene(mensaje, spec.name):
            salida[spec.name] = getattr(mensaje, spec.name)
        elif mascara is not None or spec.nullable:
            salida[spec.name] = None
    return salida


def de_cable(clase, valores):
    """Un mensaje de `clase` con los valores no nulos de `valores`."""
    mensaje = clase()
    campos = mensaje.DESCRIPTOR.fields_by_name
    for nombre, valor in valores.items():
        if valor is None or nombre not in campos:
            continue
        if campos[nombre].is_repeated:
            getattr(mensaje, nombre).extend(valor)
        else:
            setattr(mensaje, nombre, valor)
    return mensaje
