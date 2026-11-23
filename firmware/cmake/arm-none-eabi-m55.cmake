# Toolchain file: Arm GCC for the Cortex-M55 in the Nuvoton M55M1.
set(CMAKE_SYSTEM_NAME Generic)
set(CMAKE_SYSTEM_PROCESSOR arm)

set(CMAKE_C_COMPILER arm-none-eabi-gcc)
set(CMAKE_CXX_COMPILER arm-none-eabi-g++)
set(CMAKE_ASM_COMPILER arm-none-eabi-gcc)
set(CMAKE_OBJCOPY arm-none-eabi-objcopy)
set(CMAKE_SIZE arm-none-eabi-size)

# Do not try to link a host executable when CMake probes the compiler.
set(CMAKE_TRY_COMPILE_TARGET_TYPE STATIC_LIBRARY)

# Same CPU settings as Nuvoton's own project: double precision FPU, Helium, hard float.
set(M55_CPU_FLAGS "-mcpu=cortex-m55 -mfloat-abi=hard -mthumb")

set(CMAKE_C_FLAGS_INIT "${M55_CPU_FLAGS}")
set(CMAKE_CXX_FLAGS_INIT "${M55_CPU_FLAGS}")
set(CMAKE_ASM_FLAGS_INIT "${M55_CPU_FLAGS}")
set(CMAKE_EXE_LINKER_FLAGS_INIT "${M55_CPU_FLAGS}")

set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
