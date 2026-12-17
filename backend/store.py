"""DynamoDB adapter for conditional board and receipt writes."""

if __package__:
    from .reservation import TransactionConflict, TransactionUnknown
else:
    from reservation import TransactionConflict, TransactionUnknown


def transact(table_name, client, state, event, grant, auth_key, version, checked_at):
    from boto3.dynamodb.types import TypeSerializer
    from botocore.exceptions import ClientError, ConnectionError, HTTPClientError

    serializer = TypeSerializer()

    def attributes(values):
        return {key: serializer.serialize(value) for key, value in values.items()}

    scope_condition = "attribute_not_exists(allowedShelterId)"
    scope_value = {}
    if grant.get("allowedShelterId") is not None:
        scope_condition = "allowedShelterId = :site"
        scope_value = {":site": grant["allowedShelterId"]}

    conditions = [
        {"Put": {
            "TableName": table_name,
            "Item": attributes(state),
            "ConditionExpression": "#v = :v AND expiresAt = :runExpiry AND expiresAt > :now",
            "ExpressionAttributeNames": {"#v": "version"},
            "ExpressionAttributeValues": attributes({
                ":v": version, ":runExpiry": state["expiresAt"], ":now": checked_at,
            }),
        }},
        {"Put": {
            "TableName": table_name,
            "Item": attributes(event),
            "ConditionExpression": "attribute_not_exists(PK)",
        }},
        {"ConditionCheck": {
            "TableName": table_name,
            "Key": attributes({"PK": auth_key, "SK": "GRANT"}),
            "ConditionExpression": (
                "runId = :run AND actorId = :actor AND #role = :role AND "
                f"{scope_condition} AND "
                "expiresAt = :expiry AND expiresAt > :now AND "
                "(attribute_not_exists(revoked) OR revoked = :no)"
            ),
            "ExpressionAttributeNames": {"#role": "role"},
            "ExpressionAttributeValues": attributes({
                ":run": grant["runId"], ":actor": grant["actorId"], ":role": grant["role"],
                ":expiry": grant["expiresAt"], ":now": checked_at, ":no": False, **scope_value,
            }),
        }},
    ]
    try:
        client.transact_write_items(TransactItems=conditions)
    except ClientError as error:
        code = error.response["Error"]["Code"]
        if code in {"TransactionCanceledException", "TransactionConflictException"}:
            reasons = [reason.get("Code") for reason in error.response.get("CancellationReasons", [])]
            if code == "TransactionConflictException" or (
                reasons and set(reasons) <= {"None", None, "ConditionalCheckFailed", "TransactionConflict"}
            ):
                raise TransactionConflict from error
        if code in {"InternalServerError", "TransactionInProgressException", "RequestTimeout"}:
            raise TransactionUnknown from error
        raise
    except (ConnectionError, HTTPClientError) as error:
        raise TransactionUnknown from error
