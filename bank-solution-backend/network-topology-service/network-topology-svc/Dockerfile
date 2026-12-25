FROM eclipse-temurin:25-jdk
EXPOSE 5007

RUN mkdir -p /usr/app
WORKDIR /usr/app

COPY build/libs/network-topology-svc-0.0.1-SNAPSHOT.jar /usr/app/

ENV JAVA_OPTS="-Xmx256m -Dorg.apache.avro.SERIALIZABLE_PACKAGES=com.aml"

CMD exec java $JAVA_OPTS -jar network-topology-svc-0.0.1-SNAPSHOT.jar
