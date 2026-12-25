FROM eclipse-temurin:25-jdk
EXPOSE 5008

RUN mkdir -p /usr/app
WORKDIR /usr/app

COPY build/libs/customer-profile-svc-0.0.1-SNAPSHOT.jar /usr/app/

ENV JAVA_OPTS="-Xmx256m -Dorg.apache.avro.SERIALIZABLE_PACKAGES=com.aml"

CMD exec java $JAVA_OPTS -jar customer-profile-svc-0.0.1-SNAPSHOT.jar
