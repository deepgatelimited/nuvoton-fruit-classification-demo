/*
 * Runs a model library: libmodel.a and model.h, made by tools/gen_model_lib.py.
 * No TensorFlow Lite Micro. run_model() in the library calls the Ethos-U driver.
 */
#include <math.h>
#include <stddef.h>

#include "model.h"
#include "model_runner.h"

const char *MODEL_Start(ModelInfo *info)
{
    const int dims[MODEL_INPUT_RANK] = MODEL_INPUT_DIMS;

    if (MODEL_INPUT_RANK > 4)
    {
        return "model input layout not supported";
    }

    info->input = (uint8_t *)MODEL_INPUT_BUFFERS[0];
    info->inputBytes = MODEL_INPUT_SIZES[0];
    info->inputRank = MODEL_INPUT_RANK;

    for (int i = 0; i < MODEL_INPUT_RANK; i++)
    {
        info->inputDims[i] = dims[i];
    }

    info->inputSigned = (MODEL_INPUT_IS_SIGNED != 0);
    info->arena = MODEL_ARENA;
    info->arenaBytes = MODEL_ARENA_SIZE;
    info->classCount = MODEL_LABEL_COUNT;
    info->classNames = MODEL_LABELS;
    return NULL;
}

bool MODEL_Run(void)
{
    return run_model() == 0;
}

/* One output value as a real number. */
static float OutputValue(int i)
{
#if MODEL_OUTPUT_IS_SIGNED
    const int stored = ((const int8_t *)MODEL_OUTPUT_BUFFERS[0])[i];
#else
    const int stored = ((const uint8_t *)MODEL_OUTPUT_BUFFERS[0])[i];
#endif

    return (float)(stored - MODEL_OUTPUT_ZERO_POINT) * MODEL_OUTPUT_SCALE;
}

void MODEL_Best(int *classIndex, float *score)
{
    int best = 0;

    for (int i = 1; i < MODEL_LABEL_COUNT; i++)
    {
        if (OutputValue(i) > OutputValue(best))
        {
            best = i;
        }
    }

    *classIndex = best;

#if MODEL_OUTPUT_IS_LOGITS
    /* Softmax of the best class: 1 / sum of exp(value - best value). */
    float sum = 0.0f;

    for (int i = 0; i < MODEL_LABEL_COUNT; i++)
    {
        sum += expf(OutputValue(i) - OutputValue(best));
    }

    *score = 1.0f / sum;
#else
    *score = OutputValue(best);
#endif
}
