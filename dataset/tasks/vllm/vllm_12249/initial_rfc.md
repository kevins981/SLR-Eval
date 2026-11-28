
### Motivation.

Since #10674, vLLM uses Pooler to extract hidden states from the model and convert them to embeddings, class probabilities, and so on. However, this is still not user-friendly enough:

- We have separate model runners for generative and pooling models. This complicates the effort to return hidden states alongside generated text (e.g.: #6165, #11397, #11577, #11606, #11905)
- Setting the default Pooler based on downstream task only covers the common cases. It may be required to use `--override-pooler-config` which isn't that intuitive to use (e.g. #12085). Even so, we still lack support for custom processing of hidden states (e.g. #11065, #11881, #12162)

### Proposed Change.

Similar to `LogitsProcessor` (#1469), we can pass a custom `HiddenStatesProcessor` in `SamplingParams` and `PoolingParams` to postprocess the hidden states and return them in the output. This provides maximum flexibility and enables the same model to be used for different downstream tasks.

```py
# Note that we can use a different processor each time we call `llm.generate`
outputs = llm.generate(..., sampling_params=SamplingParams(hidden_states_processor=...))
custom_outputs = outputs.hidden_states_processor_outputs
```

The interface of `HiddenStatesProcessor` is similar to `VllmModelForTextGeneration.compute_logits` and `VllmModelForPooling.pooler`:

```py
H = TypeVar("H", default=torch.Tensor)
R = TypeVar("R", default=torch.Tensor)

class HiddenStatesProcessor(Protocol[H, R]):
    def __call__(self, model: VllmModel[H], hidden_states: H) -> R:
        ...
```

The default poolers for each downstream task will be implemented as built-in `HiddenStatesProcessor` classes.

- `IdentityHiddenStatesProcessor`: Returns hidden states directly (mainly for reward models)
- `NormalizeHiddenStatesProcessor`: Applies normalization to hidden states (mainly for prompt embedding)
- `SoftmaxHiddenStatesProcessor`: Applies softmax to hidden states (mainly for classification)
- `StepHiddenStatesProcessor`: Applies step processing to hidden states (mainly for PRM models)

The existing pooling APIs (`LLM.encode`, `LLM.embed`, `LLM.score`, etc.) will be updated to use these `HiddenStatesProcessor`s automatically.

To get logits from the hidden states, we can have a new hidden states processor that references the LM head of the model:

```py
class LogitsFromHiddenStatesProcessor(HiddenStatesProcessor):
    def __init__(self, lm_head_name: str = "lm_head") -> None:
        self.lm_head_name = lm_head_name

    def __call__(self, model: VllmModel, hidden_states: torch.Tensor) -> torch.Tensor:
        lm_head = getattr(model, self.lm_head_name)
        assert isinstance(lm_head, VocabParallelEmbedding)

        logits = lm_head.linear_method.apply(lm_head, hidden_states)
        return logits
```

With this design, we can also generate multi-modal outputs:

```py
class ImageFromHiddenStatesProcessor(HiddenStatesProcessor[torch.Tensor, list[Image]]):
    def __init__(self, decoder_name: str = "image_decoder") -> None:
        self.decoder_name = decoder_name
        self._to_pil_image = torchvision.transforms.v2.ToPILImage()

    # Suppose hidden_states is the output of the model's encoder without calling the vision decoder
    def __call__(self, model: VllmModel, hidden_states: torch.Tensor) -> list[Image]:
        image_decoder = getattr(model, self.decoder_name)
        images = image_decoder(hidden_states)  # Shape: [N, C, H, W]
        return [self._to_pil_image(image) for image in images.cpu()]
```

(Note: This is just one potential approach to generate multi-modal outputs in vLLM. Other methods are still up for discussion.)

Some issues to be addressed:
- How to handle TP/PP properly? Should the processor be aware of this?
- The hidden states processor is not known at startup time, so it is excluded from model profiling. This may lead to OOM issues especially if the hidden states processor calls a significant portion of the model.

### Feedback Period.

Around 2 weeks? See when I have time to work on this...

### CC List.

@simon-mo @youkaichao @robertgshaw2-redhat @ywang96 @Isotr0py @maxdebayser @flaviabeo @HwwwwwwwH 

### Any Other Things.

Since the regular model runner can also return hidden states, we should consider merging the functionality of `PoolingModelRunner` with the regular `ModelRunner` in V1 (#8779) to simplify our codebase. I think the only difference is that `PoolingModelRunner` uses dummy KV caches?

### Before submitting a new issue...

- [x] Make sure you already searched for relevant issues, and asked the chatbot living at the bottom right corner of the [documentation page](https://docs.vllm.ai/en/latest/), which can answer lots of frequently asked questions.
--