"""What the demo's services share: who is who, and the seed data.

Three framework workarounds used to live here (configuring without Django,
choosing the transport per service, signing in FastAPI). The framework now
ships them (`remote_framework.configure`, the `url` key with `grpc://`,
`remote_framework.fastapi.signed`), so they were deleted. See docs/findings/FINDINGS.md.
"""
